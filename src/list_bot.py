"""Feature 001 private-chat navigation and collaboration."""
import hashlib
import json
import re
import secrets

from lists import normalize_name

KEYBOARD = {'keyboard': [[{'text': '🛒 Show my list'}, {'text': '📚 Switch lists'}],
                         [{'text': '⚙️ Manage list'}, {'text': '➕ New list'}]],
            'resize_keyboard': True, 'is_persistent': True}
NAME_TITLE = '✏️ List name\n\n'
ERRORS = {'access': 'You no longer have access to that list.', 'owner': 'Only the creator can manage this list.',
 'context': 'This message belongs to another list or an earlier selection. Open it to continue.',
 'owner_leave': 'The creator cannot leave their own list. You can delete it for everyone instead.',
 'list_limit': 'You can own up to 5 lists and have access to 10 lists total. Please remove a list first, or try again tomorrow.',
 'name_exists': 'You already own a list with that name. Choose a different name.',
 'item_limit': 'This would exceed 200 active items per list or 200 new items per person in 24 hours.',
 'items_invalid': 'Send 1–20 visible items, with up to 160 characters per item.',
 'member_limit': 'A list has room for 5 people, including the creator and pending invitations.',
 'recipient_limit': 'That person already has access to 10 lists.',
 'share_limit': 'You have reached 10 sharing actions in 24 hours. Please try again later.',
 'invite_invalid': 'This invitation is unavailable, expired, or belongs to another account.',
 'item_stale': 'This item changed or is no longer available. The list has been refreshed.'}


def base36(n):
    n = int(n)
    if n < 0:
        raise ValueError('Negative identifier')
    alphabet = '0123456789abcdefghijklmnopqrstuvwxyz'; result = ''
    while n:
        n, digit = divmod(n, 36); result = alphabet[digit] + result
    return result or '0'


def data(action, list_id=0, context=0, *values):
    value = '|'.join(['v1', action, *(base36(n or 0) for n in (list_id, context, *values))])
    if len(value.encode()) > 64:
        raise ValueError('Button is too long')
    return value


def button(label, action, current=None, *values):
    return {'text': label, 'callback_data': data(action, current['id'] if current else 0,
            current['context_version'] if current else 0, *values)}


class ListBot:
    def __init__(self, *args, bot_username='', **kwargs):
        super().__init__(*args, **kwargs)
        self.bot_username = bot_username

    async def handle(self, update):
        callback = update.get('callback_query')
        message = callback.get('message', {}) if callback else update.get('message', {})
        sender = callback.get('from', {}) if callback else message.get('from', {})
        chat = message.get('chat', {})
        actor = sender.get('id')
        self.update_id = update['update_id']
        if await self.store.delivered(self.update_id):
            return
        valid = (type(actor) is int and actor > 0 and chat.get('type') == 'private'
                 and chat.get('id') == actor and (not self.allowed or actor in self.allowed))
        if valid:
            await self.store.register(actor, ' '.join(filter(None, [sender.get('first_name'), sender.get('last_name')])) or 'Member')
        await super().handle(update)
        if valid:
            await self.repair_status(actor)

    async def repair_status(self, actor, force=False):
        user = await self.store.user(actor)
        if not user or (not force and not user['status_dirty']):
            return
        current = await self.store.active(actor)
        if not current and not user['status_message_id']:
            return
        text = ('📍 Active list: ' + current['name'] + '\n(New items you send go here.)' if current
                else '📍 No active list. Create or choose a shopping list.')
        keys = [[button('Open list', 'open', current), button('Switch lists', 'lists')]] if current else [[button('Choose a list', 'lists')]]
        payload = {'chat_id': actor, 'text': text, 'reply_markup': {'inline_keyboard': keys}}
        message_id = user['status_message_id']
        try:
            # Check the version immediately before editing; detect races afterward too.
            latest = await self.store.user(actor)
            if latest['context_version'] != user['context_version']:
                return
            if message_id:
                result = await self.telegram.call('editMessageText', {**payload, 'message_id': message_id})
            else:
                result = await self.telegram.call('sendMessage', payload)
                if not result:
                    return
            replacement = result.get('message_id', message_id) if isinstance(result, dict) else message_id
            if replacement and user['pin_enabled'] and (force or replacement != message_id):
                await self.telegram.call('pinChatMessage', {'chat_id': actor, 'message_id': replacement, 'disable_notification': True})
            await self.store.db.query('UPDATE bot_users SET status_message_id=?,status_dirty=0 WHERE user_id=? '
                                      'AND context_version=? AND active_list_id IS ?', replacement, actor,
                                      user['context_version'], user['active_list_id'])
            latest = await self.store.user(actor)
            if latest['context_version'] != user['context_version']:
                await self.store.db.query('UPDATE bot_users SET status_dirty=1 WHERE user_id=?', actor)
        except Exception:
            # UI repair is best effort. Never log identifiers or API exception text.
            if message_id is None and 'replacement' in locals() and replacement:
                await self.store.db.query('UPDATE bot_users SET status_message_id=? WHERE user_id=? '
                    'AND context_version=?', replacement, actor, user['context_version'])
            print('Current-list indicator needs repair.')

    async def onboarding(self, actor):
        await self.send(actor, 'Create your first shopping list, or start with “My shopping list”.\n'
            'You can also simply send groceries to get started.', reply_markup={'inline_keyboard': [
                [button('Create a list', 'new')], [button('Use “My shopping list”', 'default')]]})

    async def show_list(self, chat_id, page=0, message_id=None, undo_id=None, notice=None, undo_revision=None):
        current = await self.store.active(chat_id)
        if not current:
            return await self.onboarding(chat_id)
        items, total, page, pages = await self.store.page(chat_id, page)
        text = [f"🛒 Shopping list: \"{current['name']}\" · {total} item{'s' if total != 1 else ''}"]
        if notice:
            text += ['', notice]
        members = await self.store.members(chat_id, current['id'])
        if len(members) > 1:
            text += ['Shared list · Refresh for updates.']
        text += ['', 'Tap an item when you buy it.' if items else 'All done! Send groceries to add them here.']
        text += [f"{page*10+i+1}. {item['name']}" for i, item in enumerate(items)]
        if pages > 1:
            text += [f'Page {page+1} of {pages}']
        keys = [[button('✓ '+item['name'], 'buy', current, item['id'], item['revision'], page)] for item in items]
        navigation = []
        if page:
            navigation.append(button('← Previous', 'page', current, page-1))
        if page+1 < pages:
            navigation.append(button('Next →', 'page', current, page+1))
        if navigation:
            keys.append(navigation)
        if undo_id is not None:
            keys.append([button('↩ Undo last removal', 'undo', current, undo_id, undo_revision, page)])
        keys += [[button('🔄 Refresh list', 'page', current, page)], [button('Switch lists', 'lists'), button('Manage', 'manage', current)]]
        payload = {'chat_id': chat_id, 'text': '\n'.join(text), 'reply_markup': {'inline_keyboard': keys}}
        if message_id is not None:
            await self.telegram.call('editMessageText', {**payload, 'message_id': message_id})
        else:
            await self.telegram.call('sendMessage', payload)

    async def chooser(self, actor):
        lists = await self.store.accessible(actor)
        keys = [[button(('✓ Active · ' if row['id'] == row['active_list_id'] else '') + row['name'] +
                (' · Owned' if row['owner_user_id'] == actor else ' · Shared by '+row['owner_name']),
                'open', {'id': row['id'], 'context_version': 0})] for row in lists]
        keys.append([button('➕ New list', 'new')])
        await self.send(actor, 'Your shopping lists\nChoose where new items should go.', reply_markup={'inline_keyboard': keys})

    async def problem(self, actor, result):
        keys = []
        if result.get('code') == 'context' and await self.store.get_list(actor, result.get('list_id')):
            keys = [[button('Open this list', 'open', {'id': result['list_id'], 'context_version': 0})]]
        await self.send(actor, ERRORS.get(result.get('code'), 'This action is unavailable. Please open /list and try again.'),
                        reply_markup={'inline_keyboard': keys})

    async def name_prompt(self, actor, kind, current):
        result = await self.send(actor, NAME_TITLE + ('Choose a name for your new list.' if kind == 'create'
                    else 'Choose a new name for '+current['name']+'.') + '\nReply here within 15 minutes, or /cancel.',
                    reply_markup={'force_reply': True, 'input_field_placeholder': 'Shopping list name'})
        if result:
            user = await self.store.user(actor)
            await self.store.set_dialog(actor, {'kind': kind, 'prompt_id': result['message_id'],
                'list_id': current['id'] if current else None, 'context': user['context_version']})

    async def confirm(self, actor, operation, current, text, peer=None, label=None):
        nonce = secrets.randbelow(2**31)
        await self.store.set_dialog(actor, {'kind': 'confirm', 'operation': operation, 'list_id': current['id'],
            'context': current['context_version'], 'nonce': nonce, 'peer': peer, 'label': label})
        keys = [[button('Confirm', 'confirm', current, nonce)], [button('Cancel', 'cancel')]]
        if operation == 'leave':
            keys.insert(1, [button('Leave and stop automatic additions', 'leaveblock', current, nonce)])
            text += '\nThe second option disables automatic additions from everyone; existing memberships stay.'
        await self.send(actor, text, reply_markup={'inline_keyboard': keys})

    async def management(self, actor):
        current = await self.store.active(actor)
        if not current:
            return await self.onboarding(actor)
        members = await self.store.members(actor, current['id'])
        text = f"⚙️ {current['name']}\n{len(members)} of 5 people"
        keys = []
        if current['owner_user_id'] == actor:
            keys = [[button('Rename', 'rename', current), button('Share', 'share', current)]]
            for member in members:
                text += '\n• '+member['display_name']+(' (creator)' if member['user_id'] == actor else '')
                if member['user_id'] != actor:
                    keys.append([button('Remove '+member['display_name'], 'remove', current, member['user_id'])])
            for i, invitation in enumerate(await self.store.invites(actor, current['id'])):
                keys.append([button(f'Reissue invitation {i+1}', 'reissue', current, invitation['recipient_id']),
                             button('Revoke', 'revoke', current, invitation['recipient_id'])])
            keys.append([button('Delete list for everyone', 'delete', current)])
        else:
            text += '\nOnly the creator manages the list. Everyone can shop together.'
            keys.append([button('Leave list', 'leave', current)])
        keys.append([button('Open list', 'open', current), button('Switch lists', 'lists')])
        await self.send(actor, text, reply_markup={'inline_keyboard': keys})

    async def share_prompt(self, actor, current):
        request_id = secrets.randbelow(2**31)
        result = await self.send(actor, f"Share {current['name']}\nChoose one person, then confirm. "
            'A new user will need to open an invitation and press Start once.\nUse /cancel to stop.',
            reply_markup={'keyboard': [[{'text': 'Choose a person', 'request_users': {
                'request_id': request_id, 'user_is_bot': False, 'max_quantity': 1, 'request_name': True}}]],
                'resize_keyboard': True, 'one_time_keyboard': True})
        if result:
            await self.store.set_dialog(actor, {'kind': 'select', 'request_id': request_id,
                'prompt_id': result['message_id'], 'list_id': current['id'], 'context': current['context_version']})

    async def selected_person(self, actor, selection):
        dialog = await self.store.dialog(actor)
        user = await self.store.user(actor)
        if not dialog or dialog.get('kind') != 'select' or dialog['request_id'] != selection.get('request_id') \
                or dialog['context'] != user['context_version']:
            return await self.send(actor, 'That selection expired. Open /share again.', reply_markup=KEYBOARD)
        people = selection.get('users', [])
        if len(people) != 1 or type(people[0].get('user_id')) is not int or not 0 < people[0]['user_id'] < 2**52:
            return await self.send(actor, 'Please choose one person using /share.', reply_markup=KEYBOARD)
        peer = people[0]['user_id']
        if self.allowed and peer not in self.allowed:
            return await self.send(actor, 'This bot is restricted to its configured users.', reply_markup=KEYBOARD)
        current = await self.store.get_list(actor, dialog['list_id'])
        if not current or current['owner_user_id'] != actor:
            return await self.problem(actor, {'code': 'owner'})
        label = ''.join(c for c in ' '.join(filter(None, [people[0].get('first_name'), people[0].get('last_name')]))
                        if c.isprintable())[:64] or 'the selected person'
        await self.send(actor, 'Person selected. Check the account you selected before confirming.', reply_markup=KEYBOARD)
        await self.confirm(actor, 'share', current, f"Share {current['name']} with {label}?\n"
            'They can see and edit this list. Other lists stay private.', peer, label)

    async def settings(self, actor):
        user = await self.store.user(actor)
        await self.send(actor, 'Automatic shared lists: '+('ON' if user['allow_auto_share'] else 'OFF')+
            '\nWhen off, you must open a targeted invitation to join. Existing lists stay available.',
            reply_markup={'inline_keyboard': [[button('Turn off' if user['allow_auto_share'] else 'Turn on',
                'setting', None, 0 if user['allow_auto_share'] else 1)]]})

    async def operation_result(self, actor, result, token=None):
        if not result['ok']:
            return await self.problem(actor, result)
        kind = result['kind']; current = await self.store.get_list(actor, result.get('list_id'))
        if kind in ('share', 'reissue'):
            if not current:
                return await self.problem(actor, {'code': 'access'})
            if result['code'] in ('invited','pending_invite'):
                matching = await self.store.db.query('SELECT 1 FROM list_invites WHERE list_id=? AND recipient_id=? '
                    'AND token_hash=? AND expires_at>=unixepoch()', current['id'], result['peer_id'],
                    hashlib.sha256(token.encode()).hexdigest() if token else '')
                if token and matching:
                    if not self.bot_username:
                        self.bot_username = (await self.telegram.call('getMe', {}))['username']
                    await self.send(actor, 'Send this private invitation to the selected person. It works only for their '
                        'account for 7 days. They must open it and press Start.\n'
                        f'https://t.me/{self.bot_username}?start=join_{token}', link_preview_options={'is_disabled': True})
                else:
                    await self.send(actor, 'An invitation is pending. Regenerate it to get a new private link.',
                        reply_markup={'inline_keyboard': [[button('Regenerate invitation', 'reissue', current, result['peer_id'])]]})
            else:
                await self.send(actor, f"{current['name']} is available to the selected person. Their current list stays selected.")
                if result['code'] == 'shared':
                    try:
                        delivered = await self.telegram.call('sendMessage', {'chat_id': result['peer_id'],
                            'text': f"A list was shared with you: {current['name']}", 'reply_markup': {'inline_keyboard': [
                                [button('Open list', 'open', current), button('Leave', 'leave', current)],
                                [button('Sharing settings', 'settings')]]}})
                        if not delivered:
                            await self.send(actor, 'The notification could not be delivered. They can open this bot and use /lists.')
                    except Exception:
                        await self.send(actor, 'Access was granted. The notification could not be delivered; they can use /lists.')
            return
        if kind in ('delete', 'remove', 'leave'):
            await self.send(actor, 'The list was deleted for everyone.' if kind == 'delete' else 'Membership updated.', reply_markup=KEYBOARD)
            for peer in json.loads(result.get('affected_users', '[]')):
                if peer != actor:
                    try:
                        await self.telegram.call('sendMessage', {'chat_id': peer,
                            'text': 'Your access to a shared shopping list changed. Use /lists to see your available lists.'})
                        await self.repair_status(peer)
                    except Exception:
                        pass
            return await self.show_list(actor)
        if kind == 'setting':
            return await self.settings(actor)
        if kind == 'revoke':
            return await self.send(actor, 'Invitation revoked.')
        if current:
            if kind == 'add':
                await self.send(actor, f"Added {result['item_count']} item{'s' if result['item_count'] != 1 else ''} to {current['name']}.",
                    reply_markup={'inline_keyboard': [[button('🛒 Open shopping list', 'open', current)]]})
            else:
                await self.show_list(actor, notice=('Active list: '+current['name']) if kind in ('switch','create','join') else None)
        else:
            await self.send(actor, 'This operation was already handled. Use /lists for your current lists.')

    async def handle_message(self, actor, update_id, message):
        if 'users_shared' in message:
            return await self.selected_person(actor, message['users_shared'])
        text = (message.get('text') or '').strip()
        reply = message.get('reply_to_message', {})
        feedback_reply = self.bot_user_id and reply.get('from', {}).get('id') == self.bot_user_id \
            and reply.get('text', '').startswith('💬 Feedback\n\n')
        command = text.split(maxsplit=1)[0].split('@')[0].lower() if text.startswith('/') else None
        argument = text.split(maxsplit=1)[1] if command and len(text.split(maxsplit=1)) > 1 else ''
        shortcuts = {'🛒 Show my list': '/list', '📚 Switch lists': '/lists', '⚙️ Manage list': '/manage', '➕ New list': '/newlist'}
        command = shortcuts.get(text, command)
        if command:
            await self.store.cancel(actor)
        if command == '/feedback' or (feedback_reply and not command):
            return await super().handle_message(actor, update_id, message)
        if not command and reply.get('text', '').startswith(NAME_TITLE):
            previous = await self.store.db.query('SELECT * FROM mutation_receipts WHERE update_id=? AND actor_id=?', update_id, actor)
            if previous:
                return await self.operation_result(actor, previous[0])
            dialog = await self.store.dialog(actor); user = await self.store.user(actor)
            valid = (dialog and dialog.get('kind') in ('create','rename') and dialog['prompt_id'] == reply.get('message_id')
                and reply.get('from', {}).get('id') == self.bot_user_id and reply.get('chat', {}).get('id') == actor
                and dialog['context'] == user['context_version'])
            if not valid:
                return await self.send(actor, 'That naming prompt expired or the current list changed. Use /newlist or /rename again.')
            try:
                result = await self.store.mutate(actor, update_id, dialog['kind'], list_id=dialog['list_id'],
                    context=dialog['context'], payload={'name': text})
            except ValueError as error:
                return await self.send(actor, str(error))
            await self.store.cancel(actor)
            return await self.operation_result(actor, result)
        if command == '/start' and argument.startswith('join_'):
            token = argument[5:]
            if not re.fullmatch(r'[A-Za-z0-9_-]{20,48}', token):
                return await self.problem(actor, {'code': 'invite_invalid'})
            return await self.operation_result(actor, await self.store.mutate(actor, update_id, 'join',
                payload={'token_hash': hashlib.sha256(token.encode()).hexdigest()}))
        if command in ('/start','/help'):
            await self.send(actor, '🛒 Named shopping lists\nSend groceries to add them to your active list. '
                'Use /list to shop, /lists to switch, /newlist to create, /manage to share or manage, '
                '/settings for sharing preferences, and /feedback for suggestions.\n'
                'Every shared-list member can shop; only its creator manages access.', reply_markup=KEYBOARD)
            return await self.show_list(actor)
        if command == '/list':
            return await self.show_list(actor)
        if command == '/lists':
            return await self.chooser(actor)
        if command == '/current':
            current = await self.store.active(actor)
            return await self.send(actor, 'Active list: '+current['name'] if current else 'No active shopping list. Use /lists or /newlist.', reply_markup=KEYBOARD)
        if command == '/cancel':
            return await self.send(actor, 'Cancelled. You can keep adding groceries to your current list.', reply_markup=KEYBOARD)
        if command == '/settings':
            return await self.settings(actor)
        if command == '/pin':
            enabled = argument.lower() != 'off'
            result = await self.store.mutate(actor, update_id, 'pin', payload={'enabled': enabled})
            user = await self.store.user(actor)
            if not enabled and user['status_message_id']:
                try:
                    await self.telegram.call('unpinChatMessage', {'chat_id': actor, 'message_id': user['status_message_id']})
                except Exception:
                    pass
            if enabled:
                await self.repair_status(actor, force=True)
            return await self.send(actor, 'Current-list pin '+('enabled.' if enabled else 'disabled.'))
        current = await self.store.active(actor)
        if command in ('/manage','/share','/rename','/deletelist','/leave'):
            if not current:
                return await self.onboarding(actor)
            action = {'/manage': 'manage', '/share': 'share', '/rename': 'rename', '/deletelist': 'delete', '/leave': 'leave'}[command]
            if action == 'rename' and argument:
                if current['owner_user_id'] != actor:
                    return await self.problem(actor, {'code': 'owner'})
                try:
                    return await self.operation_result(actor, await self.store.mutate(actor, update_id, 'rename',
                        list_id=current['id'], context=current['context_version'], payload={'name': argument}))
                except ValueError as error:
                    return await self.send(actor, str(error))
            return await self.manage_action(actor, action, current)
        if command == '/newlist':
            if not argument:
                return await self.name_prompt(actor, 'create', current)
            try:
                return await self.operation_result(actor, await self.store.mutate(actor, update_id, 'create', payload={'name': argument}))
            except ValueError as error:
                return await self.send(actor, str(error))
        if command not in (None, '/add'):
            return await self.send(actor, 'Use /list, /lists, /newlist, /manage, /settings or /feedback.')
        if not text:
            return await self.send(actor, 'Send groceries as text, or use /list.')
        from bot import parse_items
        try:
            names = parse_items(argument if command == '/add' else text)
            if any(not n for n in names):
                raise ValueError('Please send visible item names.')
        except ValueError as error:
            return await self.send(actor, str(error))
        await self.operation_result(actor, await self.store.mutate(actor, update_id, 'add', payload={'names': names}))

    async def manage_action(self, actor, action, current, peer=None):
        if action == 'manage':
            return await self.management(actor)
        if action == 'leave':
            if current['owner_user_id'] == actor:
                return await self.problem(actor, {'code': 'owner_leave'})
            return await self.confirm(actor, 'leave', current, f"Leave {current['name']}?")
        if current['owner_user_id'] != actor:
            return await self.problem(actor, {'code': 'owner'})
        if action == 'rename':
            return await self.name_prompt(actor, 'rename', current)
        if action == 'share':
            return await self.share_prompt(actor, current)
        if action == 'delete':
            count = (await self.store.page(actor, 0, current['id']))[1]
            members = len(await self.store.members(actor, current['id']))
            return await self.confirm(actor, 'delete', current,
                f"Delete {current['name']} for everyone?\n{count} active items; {members} people affected.\nThis cannot be undone through the bot.")
        if action in ('remove','revoke','reissue'):
            if self.allowed and peer not in self.allowed:
                return await self.problem(actor, {'code': 'access'})
            return await self.confirm(actor, action, current, f"{action.capitalize()} the selected membership or invitation for {current['name']}?", peer)

    async def handle_callback(self, actor, callback):
        raw = callback.get('data', '')
        await self.telegram.call('answerCallbackQuery', {'callback_query_id': callback['id']})
        if not re.fullmatch(r'v1\|[a-z]+(?:\|[0-9a-z]{1,13}){2,5}', raw):
            return await self.send(actor, 'These buttons are outdated. Open a fresh /list.')
        parts = raw.split('|'); action = parts[1]
        numbers = [int(n,36) for n in parts[2:]]
        if any(n > 2**63-1 for n in numbers):
            return await self.send(actor, 'These buttons are unavailable. Open /list.')
        list_id, context, *args = numbers
        if action in ('lists','settings','cancel','new','default'):
            if action == 'lists':
                return await self.chooser(actor)
            if action == 'settings':
                return await self.settings(actor)
            if action == 'cancel':
                await self.store.cancel(actor)
                return await self.send(actor, 'Cancelled.', reply_markup=KEYBOARD)
            if action == 'new':
                return await self.name_prompt(actor, 'create', await self.store.active(actor))
            return await self.operation_result(actor, await self.store.mutate(actor, self.update_id, 'create', payload={'name': 'My shopping list'}))
        if action == 'setting' and len(args) == 1 and args[0] in (0,1):
            return await self.operation_result(actor, await self.store.mutate(actor, self.update_id, 'setting', payload={'allow': bool(args[0])}))
        current = await self.store.get_list(actor, list_id)
        if not current:
            return await self.problem(actor, {'code': 'access'})
        if action == 'open':
            return await self.operation_result(actor, await self.store.mutate(actor, self.update_id, 'switch', list_id=list_id))
        user = await self.store.user(actor)
        # Leave on a sharing notification is allowed without switching the recipient's active list.
        if action == 'leave':
            return await self.manage_action(actor, action, current)
        leaving = await self.store.dialog(actor) if action in ('confirm','leaveblock') else None
        leave_confirmation = (leaving and leaving.get('operation') == 'leave' and leaving.get('list_id') == list_id
                              and args and leaving.get('nonce') == args[0])
        if user['context_version'] != context or (user['active_list_id'] != list_id and not leave_confirmation):
            return await self.problem(actor, {'code': 'context', 'list_id': list_id})
        if action in ('buy','undo') and len(args) == 3:
            item_id, revision, page = args
            result = await self.store.mutate(actor, self.update_id, 'complete' if action == 'buy' else 'undo',
                list_id=list_id, context=context, resource=item_id, payload={'revision': revision})
            if not result['ok'] and result['code'] != 'item_stale':
                return await self.problem(actor, result)
            await self.show_list(actor, page, callback['message'].get('message_id'),
                undo_id=item_id if result['ok'] and action == 'buy' else None,
                undo_revision=revision+1 if result['ok'] and action == 'buy' else None,
                notice=('✓ Bought item' if action == 'buy' else '↩ Restored item') if result['ok'] else ERRORS['item_stale'])
        elif action == 'page' and len(args) == 1:
            await self.show_list(actor, args[0], callback['message'].get('message_id'))
        elif action in ('confirm','leaveblock') and len(args) == 1:
            receipt = await self.store.db.query('SELECT * FROM mutation_receipts WHERE update_id=? AND actor_id=?', self.update_id, actor)
            if receipt:
                return await self.operation_result(actor, receipt[0])
            dialog = await self.store.dialog(actor)
            if not dialog or dialog.get('kind') != 'confirm' or dialog['nonce'] != args[0] \
                    or dialog['list_id'] != list_id or dialog['context'] != context:
                return await self.send(actor, 'That confirmation expired. Open /manage again.')
            operation = dialog['operation']; token = secrets.token_urlsafe(24)
            payload = {'token_hash': hashlib.sha256(token.encode()).hexdigest()} if operation in ('share','reissue') else {}
            if action == 'leaveblock':
                if operation != 'leave':
                    return await self.send(actor, 'This action is unavailable.')
                payload['allow'] = False
            result = await self.store.mutate(actor, self.update_id, operation, list_id=list_id, context=context,
                peer=dialog.get('peer'), payload=payload)
            await self.store.cancel(actor)
            await self.operation_result(actor, result, token=token)
        elif action in ('manage','rename','share','delete','remove','reissue','revoke'):
            await self.manage_action(actor, action, current, args[0] if args else None)
        else:
            await self.send(actor, 'This action is unavailable. Use /list or /manage.')
