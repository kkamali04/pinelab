# Third-party components

Pine Lab's own source is licensed under [Apache-2.0](LICENSE); see the [project notice](NOTICE). Third-party components retain their respective licenses and attribution. This source repository preserves the notices for its vendored chart code and adapted tutor instructions. A future packaged binary needs its own complete runtime/dependency inventory.

| Component | Identified source | Preparation status |
|---|---|---|
| TradingView Lightweight Charts | Version 5.2.1, Apache-2.0; upstream commit `b2ce010e4ad59f6556c9ed60e2b2b30feccdd2d1` | Vendored JavaScript exactly matches the published npm standalone production asset. LICENSE and NOTICE correspondence verified below. User-facing attribution and bundled/transitive notice review remain pending. |
| PyneCore | Dependency pinned to `45bc81038422fe093457e5dca6d83c9883254b46` | License copied from that exact source commit. Full built-distribution dependency notices remain to be inventoried. |
| Other Python dependencies | Locked in `uv.lock`; direct requirements are in `pyproject.toml` | Direct/transitive license and binary-distribution inventory pending. |
| fancy-canvas | npm 2.1.0, MIT, a dependency of the vendored chart library | MIT notice preserved in `third_party/licenses/fancy-canvas-LICENSE.txt`; npm archive integrity checked. The archive omits a license file, so the notice comes from upstream commit `7ece7601f05b624496f485cee65789ad691427df`. |
| tslib | 2.8.1, BSD Zero Clause; chart build helpers | Registry archive integrity checked; `third_party/licenses/tslib-LICENSE.txt` matches the package's license file. |
| Jane Street Socratic tutor | MIT, pinned source `469868f4489cbdbe178c775a0af05bb6bef63689` | Pine Lab's original tutor adaptation preserves the complete upstream notice in [the skill references](skills/pinelab-tutor/references/UPSTREAM-LICENSE.md). No endorsement or trading expertise is implied. |

Sources: [pinned Lightweight Charts LICENSE](https://github.com/tradingview/lightweight-charts/blob/b2ce010e4ad59f6556c9ed60e2b2b30feccdd2d1/LICENSE), [NOTICE](https://github.com/tradingview/lightweight-charts/blob/b2ce010e4ad59f6556c9ed60e2b2b30feccdd2d1/NOTICE), and [pinned PyneCore LICENSE](https://github.com/PyneSys/pynecore/blob/45bc81038422fe093457e5dca6d83c9883254b46/LICENSE). Saved copies are in `third_party/licenses/`.

## Chart asset provenance

Verified on 2026-11-20 against the [5.2.1 registry metadata](https://registry.npmjs.org/lightweight-charts/5.2.1) and [npm tarball](https://registry.npmjs.org/lightweight-charts/-/lightweight-charts-5.2.1.tgz), without executing package code. The tarball passed its registry SHA-512 integrity and SHA-1 checks. Its `gitHead` matches the commit behind [release v5.2.1](https://github.com/tradingview/lightweight-charts/releases/tag/v5.2.1), published 2026-08-12. The archive SHA-256 is `64310292298df4dd527494865e5d91d447f8bb397b68de3912c2a6465025ee5e`.

| Local file | SHA-256 | Verified correspondence |
|---|---|---|
| `viewer/vendor/lightweight-charts.standalone.production.js` | `e21cc5caa0226ef30bd8549c50b9ef926615f2a4ee6b4e486353477a55f598cf` | All 197,922 bytes equal `package/dist/lightweight-charts.standalone.production.js`; no normalization. |
| `third_party/licenses/lightweight-charts-LICENSE.txt` | `70c9d5382506dd184465425c08a99ad9bd6d9ac1313c252968ba0b585e5ef823` | Exact npm LICENSE and pinned upstream LICENSE bytes. |
| `third_party/licenses/lightweight-charts-NOTICE.txt` | `f76c6afab94884448f0426e30d6e9d555ca7247894cd3484e477d2f87513036e` | Exact pinned upstream NOTICE bytes; the npm tarball does not include NOTICE. |

This establishes correspondence with the published artifact, not an independently reproduced source build. The chart asset and its existing license/notice are unchanged. The [pinned upstream README](https://github.com/tradingview/lightweight-charts/blob/b2ce010e4ad59f6556c9ed60e2b2b30feccdd2d1/README.md#license) describes user-visible TradingView attribution and incorporated tslib parts. The chart link/logo was observed in Windows desktop and mobile-width browser captures, and the README credits TradingView directly. Other platform/package checks remain separate.

Additional upstream notice sources: [fancy-canvas MIT notice](https://github.com/tradingview/fancy-canvas/blob/7ece7601f05b624496f485cee65789ad691427df/LICENSE), [tslib v2.8.1 notice](https://github.com/microsoft/tslib/blob/v2.8.1/LICENSE.txt). The SHA-256 values of the saved files are `52d2ba0c8f8f4532bd524358d679693ff3dd9e40c56fe0c0c63061ed0733aa18` and `210b19e543130388c68654b7497e967119ce17145f66ab7d85688fbd70f08751`, respectively. Python packages, the optional Codex executable and their dependencies are installed separately; no virtual environment, model runtime, installer or provider binary is distributed in this source snapshot. Contributor provenance review and a complete packaged-distribution inventory remain separate work.

`pinelab_pyne.py` adapts PyneSys's Windows publication helper pattern for Pine Lab's private per-run conversions: ordinary replacement first, then a corrected NUL-terminated native rename buffer for mapped-writer promotion. It uses the pinned package's internal definitions under the preserved PyneCore license. The installed upstream package is unchanged. This is a local compatibility change, identified in execution receipts, rather than a different engine version.
