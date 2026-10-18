ALTER TABLE feedback ADD COLUMN notified_at INTEGER;
ALTER TABLE feedback ADD COLUMN notification_attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE feedback ADD COLUMN notification_retry_at INTEGER NOT NULL DEFAULT 0;
-- Existing submissions remain available in the owner reader without generating a backlog of alerts.
UPDATE feedback SET notified_at = created_at;
CREATE INDEX feedback_pending_notifications ON feedback(notification_retry_at, id)
    WHERE notified_at IS NULL AND notification_attempts < 8;
