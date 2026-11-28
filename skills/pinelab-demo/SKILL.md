---
name: pinelab-demo
description: Capture clear Pine Lab screenshots and assemble a concise feature grid from the actual chart, results, retained history and Assistant UI. Use for README images and product walkthrough documentation.
---

# Explain Pine Lab in pictures

Read `../pinelab-setup/SKILL.md` and `../../docs/VALIDATION.md`. Use a dedicated
browser and an isolated profile; keep raw traces, private data and capture
scripts outside the source tree. Prefer still images with short captions.

Choose a few distinct features, such as charting, results, saved replay and the
Assistant. Capture the real UI at a usable viewport. Keep each image focused,
review it at its final README size and link to the full image. A four-panel grid
can explain the product without repeating the same view or adding decoration.
Use one sentence per feature; keep recorder/tool names out of feature captions.

For real-stock pictures, import verified provider data privately. Record symbol,
source, period, granularity, currency and adjustment status. Never relabel
synthetic prices as real stock data. Keep historical/as-of and replay labels.
Use only generic/public strategy rules and preserve the actual results,
including losses. Raw market exports do not belong in the source repository.

For backtest/history pictures, record the actual retained run ID, spec and input
identity. Confirm replay opens the stored result without a new run. A static
Assistant connection screen needs no model request; do not fake a conversation.
If a real answer is required, let the user sign in and retain the actual receipts.
Keep login codes, account identifiers and unrelated chats out of captures.

Review the whole README at desktop and narrow widths. Check image overflow,
legible captions, coherent crops and distinct feature views. Emulated widths are
layout evidence, not physical-device verification. Follow the exact media
allowlist/checksum process before committing images. Record provenance in
`../../docs/assets/ASSET-SOURCES.md`. Use video only when requested and label edits.
