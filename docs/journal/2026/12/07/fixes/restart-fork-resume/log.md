# Change history

## 2026-12-07

- Fixed the /exit → relaunch fork loss: the startup orphan sweep keeps a running lease while a router still serves its conversation, and the sweep now sees the launching router's own (possibly flat) instance directory. Unit, Linux and isolated real-CLI E2E evidence recorded.
