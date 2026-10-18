"""Multi-list persistence. A database trigger atomically applies each receipt."""
import json
import secrets
import unicodedata


def normalize_name(value):
    value = unicodedata.normalize('NFC', ' '.join(value.split()))
    value = ''.join(c for c in value if c.isprintable() or c in '\u200c\u200d').strip()
    if not 1 <= len(value) <= 40 or not any(c.isprintable() and not c.isspace() for c in value):
        raise ValueError('Use a visible list name with 1–40 characters.')
    return value, value.casefold()


class ListStore:
    def __init__(self, db):
        self.db = db

    async def register(self, actor, label='Member'):
        label = ''.join(c for c in label if c.isprintable())[:64] or 'Member'
        await self.db.query('INSERT INTO bot_users(user_id,display_name) VALUES (?,?) '
                            'ON CONFLICT(user_id) DO UPDATE SET display_name=excluded.display_name '
                            'WHERE display_name!=excluded.display_name', actor, label)

    async def user(self, actor):
        rows = await self.db.query('SELECT * FROM bot_users WHERE user_id=?', actor)
        return rows[0] if rows else None

    async def active(self, actor):
        rows = await self.db.query('SELECT l.*,u.context_version FROM bot_users u '
            'JOIN list_members m ON m.user_id=u.user_id AND m.list_id=u.active_list_id '
            'JOIN shopping_lists l ON l.id=m.list_id WHERE u.user_id=? AND l.deleted_at IS NULL', actor)
        return rows[0] if rows else None

    async def get_list(self, actor, list_id):
        rows = await self.db.query('SELECT l.*,u.context_version,u.display_name AS viewer_name '
            'FROM list_members m JOIN shopping_lists l ON l.id=m.list_id JOIN bot_users u ON u.user_id=m.user_id '
            'WHERE m.user_id=? AND m.list_id=? AND l.deleted_at IS NULL', actor, list_id)
        return rows[0] if rows else None

    async def accessible(self, actor):
        return await self.db.query('SELECT l.id,l.name,l.owner_user_id,o.display_name AS owner_name,'
            'u.active_list_id FROM list_members m JOIN shopping_lists l ON l.id=m.list_id '
            'JOIN bot_users o ON o.user_id=l.owner_user_id JOIN bot_users u ON u.user_id=m.user_id '
            'WHERE m.user_id=? AND l.deleted_at IS NULL ORDER BY l.id LIMIT 10', actor)

    async def mutate(self, actor, update, kind, list_id=None, context=None, resource=None, peer=None, payload=None):
        payload = dict(payload or {})
        if kind in ('create', 'rename'):
            payload['name'], payload['name_key'] = normalize_name(payload.get('name', ''))
        if kind == 'add':
            names = payload.get('names', [])
            if (not isinstance(names, list) or not 1 <= len(names) <= 20
                    or any(not isinstance(n, str) or not n.strip() or len(n) > 160 for n in names)):
                return {'ok': 0, 'code': 'items_invalid', 'list_id': list_id}
        if kind in ('share', 'reissue'):
            payload.setdefault('token_hash', secrets.token_hex(32))
        if context is None:
            user = await self.user(actor)
            context = user['context_version'] if user else 0
        await self.db.query('INSERT INTO mutation_receipts(update_id,actor_id,kind,list_id,context_version,'
            'resource_id,peer_id,payload) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(update_id) DO NOTHING',
            update, actor, kind, list_id, context, resource, peer, json.dumps(payload, ensure_ascii=False))
        rows = await self.db.query('SELECT update_id,actor_id,kind,list_id,resource_id,peer_id,ok,code,'
            'affected_users,item_count FROM mutation_receipts WHERE update_id=? AND actor_id=?', update, actor)
        return rows[0] if rows else {'ok': 0, 'code': 'access', 'list_id': None}

    async def add(self, actor, update, names):
        await self.register(actor)
        return await self.mutate(actor, update, 'add', payload={'names': names})

    async def page(self, actor, page=0, list_id=None):
        current = await self.get_list(actor, list_id) if list_id else await self.active(actor)
        if not current:
            return [], 0, 0, 1
        access = ('EXISTS(SELECT 1 FROM list_members m JOIN shopping_lists l ON l.id=m.list_id '
                  'WHERE m.list_id=items.list_id AND m.user_id=? AND l.deleted_at IS NULL)')
        rows = await self.db.query('SELECT count(*) AS total FROM items WHERE list_id=? AND completed_at IS NULL AND '+access,
                                   current['id'], actor)
        total = rows[0]['total']; pages = max(1, (total+9)//10); page = max(0,min(page,pages-1))
        items = await self.db.query('SELECT id,name,revision FROM items WHERE list_id=? AND completed_at IS NULL AND '+access+
                                   ' ORDER BY id LIMIT 10 OFFSET ?', current['id'], actor, page*10)
        return items, total, page, pages

    async def members(self, actor, list_id):
        if not await self.get_list(actor, list_id):
            return []
        return await self.db.query('SELECT m.user_id,u.display_name FROM list_members m JOIN bot_users u '
            'ON u.user_id=m.user_id JOIN shopping_lists l ON l.id=m.list_id '
            'WHERE m.list_id=? AND l.deleted_at IS NULL AND EXISTS(SELECT 1 FROM list_members mine '
            'WHERE mine.list_id=m.list_id AND mine.user_id=?) ORDER BY m.joined_at,m.user_id LIMIT 5', list_id, actor)

    async def invites(self, actor, list_id):
        current = await self.get_list(actor, list_id)
        if not current or current['owner_user_id'] != actor:
            return []
        return await self.db.query('SELECT recipient_id,expires_at FROM list_invites i WHERE list_id=? '
            'AND expires_at>=unixepoch() AND EXISTS(SELECT 1 FROM shopping_lists l JOIN list_members m ON m.list_id=l.id '
            'WHERE l.id=i.list_id AND l.owner_user_id=? AND m.user_id=? AND l.deleted_at IS NULL) LIMIT 4', list_id, actor, actor)

    async def set_dialog(self, actor, value):
        await self.db.query('UPDATE bot_users SET dialog=?,dialog_expires_at=unixepoch()+900 WHERE user_id=?',
                            json.dumps(value, ensure_ascii=False), actor)

    async def dialog(self, actor):
        rows = await self.db.query('SELECT dialog FROM bot_users WHERE user_id=? AND dialog_expires_at>=unixepoch()', actor)
        return json.loads(rows[0]['dialog']) if rows and rows[0]['dialog'] else None

    async def cancel(self, actor):
        await self.db.query('UPDATE bot_users SET dialog=NULL,dialog_expires_at=NULL WHERE user_id=? AND dialog IS NOT NULL', actor)

    async def cleanup_lists(self):
        await self.db.batch([
            ('DELETE FROM list_invites WHERE token_hash IN(SELECT token_hash FROM list_invites WHERE expires_at<unixepoch() LIMIT 500)', ()),
            ('UPDATE bot_users SET dialog=NULL,dialog_expires_at=NULL WHERE user_id IN('
             'SELECT user_id FROM bot_users WHERE dialog_expires_at<unixepoch() LIMIT 500)', ()),
            ('DELETE FROM mutation_receipts WHERE update_id IN(SELECT update_id FROM mutation_receipts '
             'WHERE created_at<unixepoch()-604800 LIMIT 5000)', ()),
            ('DELETE FROM items WHERE id IN(SELECT i.id FROM shopping_lists l JOIN items i ON i.list_id=l.id '
             'WHERE l.deleted_at IS NOT NULL ORDER BY l.deleted_at,l.id,i.id LIMIT 500)', ()),
            ('DELETE FROM shopping_lists WHERE id IN(SELECT l.id FROM shopping_lists l WHERE deleted_at<unixepoch()-604800 '
             'AND NOT EXISTS(SELECT 1 FROM items WHERE list_id=l.id) '
             'AND NOT EXISTS(SELECT 1 FROM bot_users WHERE active_list_id=l.id) LIMIT 100)', ()),
        ])
        remaining = await self.db.query('SELECT 1 FROM shopping_lists l WHERE l.deleted_at IS NOT NULL '
            'AND EXISTS(SELECT 1 FROM items WHERE list_id=l.id) LIMIT 1')
        if remaining:
            print('Deleted-list cleanup backlog remains.')
