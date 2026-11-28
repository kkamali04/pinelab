# Contributing

This is a pre-release source candidate licensed under [Apache-2.0](LICENSE). Start with the [Windows source setup](docs/SETUP.md) and read the roadmap before submitting work.

Keep changes small and traceable. State what changed and which checks ran. Use synthetic fixtures and temporary state for offline tests. Label live-model, market-data, browser, device and packaged-executable results accurately; do not claim a skipped or mocked test proves a live workflow.

Keep local transcripts, databases, accounts, provider data, browser profiles, credentials and signing material out of Git. Configure secrets locally by variable name. Before sharing a diff, run `python -X utf8 scripts/check_public_tree.py`; staged commits also run the configured staged-content hook.

The source launcher now provides a separate local profile, activation-free startup, CSV import, synthetic demo and locked dependencies. Further work includes real-account agent verification, clean-machine CI, packaged/physical-device testing and vendor attribution review. Keep optional cloud services and autonomous-agent work separate from this local milestone.
