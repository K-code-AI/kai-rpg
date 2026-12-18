-- Character portraits: the original PNG bytes, base64-encoded, so campaign
-- export/import (JSON) carries them too. Empty = no portrait.
ALTER TABLE character ADD COLUMN portrait TEXT NOT NULL DEFAULT '';
