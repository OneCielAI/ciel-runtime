# Change history

## 2026-12-07

- Installed 0.2.51-theta.20261207-154735.57c6e76 on Andy, npm global, Celly and Prody (no restart); Andy told the build id.
- Fixed the /exit → relaunch fork loss: the startup orphan sweep keeps a running lease while a router still serves its conversation, and the sweep now sees the launching router's own (possibly flat) instance directory. Unit, Linux and isolated real-CLI E2E evidence recorded.
