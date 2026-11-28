-- 0008: the narrative style is chosen at campaign creation and stays locked.
-- Existing campaigns keep 'novel' (their turns already recorded styles).
ALTER TABLE campaign ADD COLUMN style TEXT NOT NULL DEFAULT 'novel';
