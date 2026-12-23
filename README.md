# openvps-unit-lint

أداة بتفحص ملفات systemd قبل ما تتحط على السيرفر: خدمة من غير `ExecStart`، أمر مش بمسار كامل، خدمة مش هترجع تشتغل بعد أي كراش، خدمة شغالة root من غير ما تقول، وحدة مش هتعرف تعملها enable، وتايمر من غير أي trigger. بايثون 3 بدون مكتبات.

Lints systemd unit files before they reach the server: a service with no `ExecStart`, a command that is not an absolute path, a service that stays down after a crash, one running as root by default, a unit that cannot be enabled, a timer with no trigger. Pure Python 3, no dependencies.

## التثبيت / Install

```bash
git clone https://github.com/OpenVPS/openvps-unit-lint.git
cd openvps-unit-lint
```

## الاستخدام / Usage

```bash
# لف على كل الوحدات في فولدر
python3 unit_lint.py /etc/systemd/system

# ملف واحد
python3 unit_lint.py shop-api.service

# JSON للماكينة
python3 unit_lint.py /etc/systemd/system --json
```

مثال مخرجات / Example output:

```text
units/bad.service
  HIGH   relative-execstart       ExecStart must start with an absolute path: python3 worker.py
  MEDIUM no-restart               Restart=no, so the service stays down after a crash
  MEDIUM runs-as-root             no User= set, so the service runs as root
  MEDIUM missing-wantedby         no WantedBy in [Install], so the unit cannot be enabled
  LOW    no-hardening             no ProtectSystem, ProtectHome, PrivateTmp or NoNewPrivileges

summary: 1 unit checked, 1 high, 3 medium, 1 low
FAILED: 1 high finding
```

## إيه اللي بيتفحص / What it checks

| الحالة / Finding | الخطورة / Severity |
| --- | --- |
| `missing-execstart` | high |
| `relative-execstart` (الأمر مش بمسار كامل) | high |
| `missing-timer-section` / `no-trigger` | high |
| `multiple-execstart` مع `Type=simple` | medium |
| `no-restart` | medium |
| `runs-as-root` (من غير `User=`) | medium |
| `missing-install` / `missing-wantedby` | medium |
| `missing-unit-section` | medium |
| `missing-description` | low |
| `explicit-root` | low |
| `no-hardening` (مفيش أي hardening) | low |

الوحدات من نوع `oneshot` أو `RemainAfterExit=yes` مش بيتطلب منها `Restart`.

`oneshot` units and units with `RemainAfterExit=yes` are not expected to restart.

## الخيارات / Options

- `--fail-on high|any|none`: إمتى يفشل الأمر (الافتراضي high) / what fails the run.
- `--json`: مخرجات JSON / JSON output.

## أكواد الخروج / Exit codes

- `0`: مفيش findings على المستوى المطلوب / nothing at the chosen level.
- `1`: فيه findings بالخطورة المطلوبة / findings at the chosen severity.
- `2`: مفيش أي ملف وحدة اتلقى / no unit file found.

## قبل النشر / Before a deploy

```bash
python3 unit_lint.py ./deploy/units || { echo "unit files have problems, deploy cancelled"; exit 1; }
```

## ملاحظات / Notes

الأداة بتقرا الصيغة نفسها اللي systemd بيقراها: أقسام بين أقواس مربعة، و`key=value`، وسطور بتكمل بشرطة في الآخر. الأوامر لازم تبدأ بمسار كامل، وده نفس اللي systemd بيطلبه، لكن `ExecStartPre=/bin/sh -c ...` مش هيظهر مشكلة لأنه بيبدأ بمسار.

It reads the same shape systemd does: bracketed sections, `key=value`, and continuation lines ending with a backslash. Commands must start with an absolute path, which is what systemd requires too; something like `ExecStartPre=/bin/sh -c ...` is fine because it starts with a path.

الأداة مش بتشغّل `systemd-analyze`، فمش بتتحقق من أسماء الخيارات نفسها، وبتشتغل على أي جهاز حتى لو مش عليه systemd.

It does not call `systemd-analyze`, so it does not verify that a directive name exists; it runs anywhere, even where systemd is not installed.

## الترخيص / License

MIT
