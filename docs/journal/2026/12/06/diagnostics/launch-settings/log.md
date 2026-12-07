# Log

## 2026-12-06

- Walkie `base_url` aligned with the working session (central router; local node through gateway discovery). Launch model check now selects `_Walkie_P1`.
- API keys checked: CielAiRouter key accepted by both gateways; meta/opencode backup keys rejected (401), not restored. Launch refusal traced to capability-less rows from the local gateway at `127.0.0.1:20128`.
- Registered runtime HOME version constant aligned with theta; Walkie `current_model` restored to `_Walkie_P1`; backups under `repair-backups/walkie-20261206-032343`.
- Found registered HOME reporting `0.2.51` and Walkie model `_Walkie_Opus55-Sol61-Fast`.
