# Support

AIM Deploy runs on your machine. It adds no telemetry, apart from one optional anonymous count that is off unless you turn it on (see [docs/PRIVACY.md](docs/PRIVACY.md)). A bug report needs your environment and the exact error output. Remove API keys and private data before you paste logs.

## Where to go

| Need | Where |
|---|---|
| Usage questions and ideas | [GitHub Discussions](https://github.com/XLNC-co/xlnc-aim-deploy/discussions) (Q&A and Ideas) |
| A reproducible bug | The [bug report form](https://github.com/XLNC-co/xlnc-aim-deploy/issues/new?template=bug.yml) |
| A security vulnerability | Private report to `matt@xlnc.co` with the subject `Security: AIM Deploy`, or the [GitHub Security tab](https://github.com/XLNC-co/xlnc-aim-deploy/security). Do not open a public issue. See [SECURITY.md](SECURITY.md). |
| A scale or judge calibration request | The [scale calibration request form](https://github.com/XLNC-co/xlnc-aim-deploy/issues/new?template=scale_calibration_request.yml) |
| Calibrated pack updates | XLNC Annual Updates: `matt@xlnc.co` |

Start with [docs/QUICKSTART.md](docs/QUICKSTART.md) for a first measurement. Read [docs/CONCEPTS.md](docs/CONCEPTS.md) for the measurement ideas. Read [docs/INTENDED_USE.md](docs/INTENDED_USE.md) for what is measured, what is not, and the uses that are out of scope. Use [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) when a command or the local UI fails. Product questions are also answered in the [XLNC FAQ](https://xlnc.co/faq?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027).

Annual Updates include a monthly check for quiet unreported drift and a weekly check for better, faster, or cheaper models. XLNC updates a signed pack only when that check finds a useful change.

## What to include in a bug report

AIM Deploy does not send run data to XLNC. Include:

- Operating system and Python version
- AIM Deploy version or commit
- Whether you used the CLI or the local UI
- The scale or pack you used
- The exact command or UI action
- The exact error message or log snippet
- The sanitized diagnostics block from `python3 -m aim.deploy.tools.doctor`, or from **Copy diagnostics** in the local UI **? Help** drawer
- Minimal steps to reproduce
- Expected behavior and actual behavior

The bundled packs are COMMUNITY / UNSIGNED. They are not a credential.

## License

The code, data files, and calibration packs in this repository are Apache-2.0. Patent pending.
