-- Keep repeated memberships and pending invitations out of new-share quotas.
-- Replacing the trigger is transactional; no item or membership is rewritten.
DROP TRIGGER apply_list_operation;
CREATE TRIGGER apply_list_operation AFTER INSERT ON mutation_receipts BEGIN
 UPDATE mutation_receipts SET list_id=CASE
   WHEN kind='join' THEN (SELECT list_id FROM list_invites WHERE token_hash=json_extract(payload,'$.token_hash')
      AND recipient_id=actor_id AND expires_at>=unixepoch())
   WHEN kind='create' THEN NULL
   ELSE coalesce(list_id,(SELECT active_list_id FROM bot_users WHERE user_id=actor_id)) END
 WHERE update_id=NEW.update_id;

 UPDATE mutation_receipts SET code=CASE
  WHEN kind NOT IN('create','add','switch','rename','share','reissue','revoke','join','remove','leave','delete','complete','undo','setting','pin') THEN 'invalid'
  WHEN NOT EXISTS(SELECT 1 FROM bot_users WHERE user_id=actor_id) THEN 'invalid'
  WHEN kind NOT IN('create','setting','pin','join','add') AND NOT EXISTS(
    SELECT 1 FROM list_members m JOIN shopping_lists l ON l.id=m.list_id
    WHERE m.user_id=actor_id AND m.list_id=mutation_receipts.list_id AND l.deleted_at IS NULL) THEN 'access'
  WHEN kind IN('add','complete','undo') AND list_id IS NOT NULL AND NOT EXISTS(
    SELECT 1 FROM bot_users u JOIN list_members m ON m.user_id=u.user_id AND m.list_id=u.active_list_id
    JOIN shopping_lists l ON l.id=m.list_id WHERE u.user_id=actor_id AND l.id=mutation_receipts.list_id
    AND l.deleted_at IS NULL AND u.context_version=mutation_receipts.context_version) THEN 'context'
  WHEN kind IN('rename','delete','share','reissue','revoke','remove','leave') AND context_version !=
    (SELECT context_version FROM bot_users WHERE user_id=actor_id) THEN 'context'
  WHEN kind IN('rename','delete','share','reissue','revoke','remove') AND NOT EXISTS(
    SELECT 1 FROM shopping_lists WHERE id=mutation_receipts.list_id AND owner_user_id=actor_id AND deleted_at IS NULL) THEN 'owner'
  WHEN kind='leave' AND EXISTS(SELECT 1 FROM shopping_lists WHERE id=list_id AND owner_user_id=actor_id) THEN 'owner_leave'
  WHEN kind='remove' AND peer_id=(SELECT owner_user_id FROM shopping_lists WHERE id=list_id) THEN 'owner_leave'
  WHEN kind IN('create','add') AND (kind='create' OR list_id IS NULL) AND (
    (SELECT count(*) FROM shopping_lists WHERE owner_user_id=actor_id AND deleted_at IS NULL)>=5 OR
    (SELECT count(*) FROM list_members WHERE user_id=actor_id)>=10 OR
    (SELECT coalesce(sum(created_list),0) FROM mutation_receipts r WHERE r.actor_id=mutation_receipts.actor_id AND r.created_at>=unixepoch()-86400)>=5) THEN 'list_limit'
  WHEN kind IN('create','rename') AND EXISTS(SELECT 1 FROM shopping_lists l
    WHERE l.owner_user_id=actor_id AND l.deleted_at IS NULL AND l.name_key=json_extract(payload,'$.name_key')
    AND (kind='create' OR l.id!=mutation_receipts.list_id)) THEN 'name_exists'
  WHEN kind='add' AND (json_array_length(json_extract(payload,'$.names')) NOT BETWEEN 1 AND 20) THEN 'items_invalid'
  WHEN kind='add' AND ((SELECT count(*) FROM items WHERE items.list_id=mutation_receipts.list_id AND completed_at IS NULL)
      +json_array_length(json_extract(payload,'$.names'))>200 OR
    (SELECT coalesce(sum(item_count),0) FROM mutation_receipts r WHERE r.actor_id=mutation_receipts.actor_id AND r.created_at>=unixepoch()-86400)
      +json_array_length(json_extract(payload,'$.names'))>200) THEN 'item_limit'
  WHEN kind IN('share','reissue') AND (peer_id IS NULL OR peer_id<=0) THEN 'invalid'
  WHEN kind IN('share','reissue') AND peer_id!=actor_id AND NOT EXISTS(
    SELECT 1 FROM list_members WHERE list_id=mutation_receipts.list_id AND user_id=peer_id) AND (
    (SELECT count(*) FROM list_members WHERE list_id=mutation_receipts.list_id)+
    (SELECT count(*) FROM list_invites WHERE list_id=mutation_receipts.list_id AND expires_at>=unixepoch() AND recipient_id!=peer_id)>=5) THEN 'member_limit'
  WHEN kind='share' AND NOT EXISTS(SELECT 1 FROM list_members WHERE list_id=mutation_receipts.list_id AND user_id=peer_id)
    AND NOT EXISTS(SELECT 1 FROM list_invites WHERE list_id=mutation_receipts.list_id AND recipient_id=peer_id AND expires_at>=unixepoch())
    AND (SELECT count(*) FROM mutation_receipts r WHERE r.actor_id=mutation_receipts.actor_id AND r.kind='share'
      AND r.ok=1 AND r.code IN('shared','invited') AND r.created_at>=unixepoch()-86400)>=10 THEN 'share_limit'
  WHEN kind='reissue' AND NOT EXISTS(SELECT 1 FROM list_invites WHERE list_id=mutation_receipts.list_id AND recipient_id=peer_id) THEN 'invite_invalid'
  WHEN kind IN('share','reissue') AND EXISTS(SELECT 1 FROM bot_users WHERE user_id=peer_id AND allow_auto_share=1)
    AND NOT EXISTS(SELECT 1 FROM list_members WHERE list_id=mutation_receipts.list_id AND user_id=peer_id)
    AND (SELECT count(*) FROM list_members WHERE user_id=peer_id)>=10 THEN 'recipient_limit'
  WHEN kind='join' AND (list_id IS NULL OR NOT EXISTS(
    SELECT 1 FROM list_invites i JOIN shopping_lists l ON l.id=i.list_id WHERE i.token_hash=json_extract(payload,'$.token_hash')
    AND i.recipient_id=actor_id AND i.expires_at>=unixepoch() AND l.deleted_at IS NULL AND l.owner_user_id=i.creator_id)) THEN 'invite_invalid'
  WHEN kind='join' AND NOT EXISTS(SELECT 1 FROM list_members WHERE list_id=mutation_receipts.list_id AND user_id=actor_id)
    AND (SELECT count(*) FROM list_members WHERE user_id=actor_id)>=10 THEN 'list_limit'
  WHEN kind IN('complete','undo') AND NOT EXISTS(SELECT 1 FROM items i WHERE i.id=resource_id AND i.list_id=mutation_receipts.list_id
    AND i.revision=json_extract(payload,'$.revision') AND ((kind='complete' AND i.completed_at IS NULL)
    OR (kind='undo' AND i.completed_at>=unixepoch()-604800))) THEN 'item_stale'
  WHEN kind='undo' AND (SELECT count(*) FROM items WHERE list_id=mutation_receipts.list_id AND completed_at IS NULL)>=200 THEN 'item_limit'
  ELSE 'ok' END WHERE update_id=NEW.update_id;
 UPDATE mutation_receipts SET ok=(code='ok') WHERE update_id=NEW.update_id;

 INSERT INTO shopping_lists(owner_user_id,name,name_key,created_update)
 SELECT actor_id,CASE WHEN kind='create' THEN json_extract(payload,'$.name') ELSE 'My shopping list' END,
 CASE WHEN kind='create' THEN json_extract(payload,'$.name_key') ELSE 'my shopping list' END,update_id
 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND (kind='create' OR (kind='add' AND list_id IS NULL));
 UPDATE mutation_receipts SET list_id=(SELECT id FROM shopping_lists WHERE created_update=NEW.update_id),created_list=1
 WHERE update_id=NEW.update_id AND ok=1 AND (kind='create' OR (kind='add' AND list_id IS NULL));
 INSERT OR IGNORE INTO list_members(list_id,user_id) SELECT list_id,actor_id FROM mutation_receipts
 WHERE update_id=NEW.update_id AND ok=1 AND created_list=1;
 UPDATE bot_users SET active_list_id=(SELECT list_id FROM mutation_receipts WHERE update_id=NEW.update_id),
 context_version=context_version+1,status_dirty=1,dialog=NULL,dialog_expires_at=NULL
 WHERE user_id=NEW.actor_id AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND (created_list=1 OR kind IN('switch','join')))
 AND active_list_id IS NOT (SELECT list_id FROM mutation_receipts WHERE update_id=NEW.update_id);

 INSERT INTO items(chat_id,name,source_update,source_index,list_id)
 SELECT r.actor_id,j.value,r.update_id,cast(j.key AS INTEGER),r.list_id
 FROM mutation_receipts r,json_each(r.payload,'$.names') j WHERE r.update_id=NEW.update_id AND r.ok=1 AND r.kind='add';
 UPDATE mutation_receipts SET item_count=json_array_length(json_extract(payload,'$.names'))
 WHERE update_id=NEW.update_id AND ok=1 AND kind='add';
 UPDATE items SET completed_at=CASE WHEN NEW.kind='complete' THEN unixepoch() ELSE NULL END,revision=revision+1
 WHERE id=NEW.resource_id AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND kind IN('complete','undo'));
 UPDATE shopping_lists SET name=json_extract(NEW.payload,'$.name'),name_key=json_extract(NEW.payload,'$.name_key'),revision=revision+1
 WHERE id=NEW.list_id AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND kind='rename');
 UPDATE bot_users SET status_dirty=1 WHERE active_list_id=NEW.list_id AND EXISTS(
 SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND kind='rename');

 UPDATE mutation_receipts SET code=CASE
 WHEN EXISTS(SELECT 1 FROM list_members WHERE list_id=mutation_receipts.list_id AND user_id=peer_id) THEN 'already'
 WHEN EXISTS(SELECT 1 FROM bot_users WHERE user_id=peer_id AND allow_auto_share=1) THEN 'shared'
 WHEN kind='share' AND EXISTS(SELECT 1 FROM list_invites WHERE list_id=mutation_receipts.list_id AND recipient_id=peer_id AND expires_at>=unixepoch()) THEN 'pending_invite'
 ELSE 'invited' END WHERE update_id=NEW.update_id AND ok=1 AND kind IN('share','reissue');
 DELETE FROM list_invites WHERE list_id=(SELECT list_id FROM mutation_receipts WHERE update_id=NEW.update_id)
 AND recipient_id=NEW.peer_id AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND code!='pending_invite' AND kind IN('share','reissue','revoke'));
 INSERT OR IGNORE INTO list_members(list_id,user_id) SELECT list_id,peer_id FROM mutation_receipts
 WHERE update_id=NEW.update_id AND ok=1 AND code='shared';
 UPDATE bot_users SET active_list_id=(SELECT list_id FROM mutation_receipts WHERE update_id=NEW.update_id),context_version=context_version+1,status_dirty=1
 WHERE user_id=NEW.peer_id AND active_list_id IS NULL AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND code='shared');
 INSERT INTO list_invites(token_hash,list_id,creator_id,recipient_id,expires_at)
 SELECT json_extract(payload,'$.token_hash'),list_id,actor_id,peer_id,unixepoch()+604800
 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND code='invited';
 INSERT OR IGNORE INTO list_members(list_id,user_id) SELECT list_id,actor_id FROM mutation_receipts
 WHERE update_id=NEW.update_id AND ok=1 AND kind='join';
 DELETE FROM list_invites WHERE token_hash=json_extract(NEW.payload,'$.token_hash')
 AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND kind='join');

 UPDATE mutation_receipts SET affected_users=CASE WHEN kind='delete' THEN
  (SELECT json_group_array(user_id) FROM list_members WHERE list_id=mutation_receipts.list_id)
  WHEN kind='leave' THEN json_array(actor_id) ELSE json_array(peer_id) END
 WHERE update_id=NEW.update_id AND ok=1 AND kind IN('remove','leave','delete');
 UPDATE shopping_lists SET deleted_at=unixepoch(),name=NULL,name_key=NULL,revision=revision+1
 WHERE id=NEW.list_id AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND kind='delete');
 DELETE FROM list_members WHERE list_id=(SELECT list_id FROM mutation_receipts WHERE update_id=NEW.update_id)
 AND user_id IN(SELECT value FROM json_each((SELECT affected_users FROM mutation_receipts WHERE update_id=NEW.update_id)))
 AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND kind IN('remove','leave','delete'));
 DELETE FROM list_invites WHERE list_id=(SELECT list_id FROM mutation_receipts WHERE update_id=NEW.update_id)
 AND (NEW.kind='delete' OR recipient_id IN(SELECT value FROM json_each((SELECT affected_users FROM mutation_receipts WHERE update_id=NEW.update_id))))
 AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND kind IN('remove','leave','delete'));
 UPDATE bot_users SET active_list_id=(SELECT l.id FROM list_members m JOIN shopping_lists l ON l.id=m.list_id
   WHERE m.user_id=bot_users.user_id AND l.deleted_at IS NULL ORDER BY (l.owner_user_id=m.user_id) DESC,l.id LIMIT 1),
 context_version=context_version+1,status_dirty=1,dialog=NULL,dialog_expires_at=NULL
 WHERE active_list_id=(SELECT list_id FROM mutation_receipts WHERE update_id=NEW.update_id)
 AND user_id IN(SELECT value FROM json_each((SELECT affected_users FROM mutation_receipts WHERE update_id=NEW.update_id)))
 AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND kind IN('remove','leave','delete'));
 UPDATE bot_users SET allow_auto_share=json_extract(NEW.payload,'$.allow') WHERE user_id=NEW.actor_id
 AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND (kind='setting' OR (kind='leave' AND json_extract(payload,'$.allow')=0)));
 UPDATE bot_users SET pin_enabled=json_extract(NEW.payload,'$.enabled'),status_dirty=1 WHERE user_id=NEW.actor_id
 AND EXISTS(SELECT 1 FROM mutation_receipts WHERE update_id=NEW.update_id AND ok=1 AND kind='pin');
 UPDATE mutation_receipts SET payload=NULL WHERE update_id=NEW.update_id;
END;
