# LKExperienceEnhancement

Centralized static asset repository for `BuiltInMods/LKExperienceEnhancement/` across LocalizedKorabli Live localization repositories.

These files are consumed by `mk-i18n-pivot`'s `publish-mods.yml` workflow, which trims, maps, and stages per-language assets into each Live repository before writing `zzzz_lk_compat_*.mo` and repacking `BuiltInMods/LKExperienceEnhancement.zip`.

> **Note:** Compiled gettext catalogs under `texts/ru/LC_MESSAGES/*.mo` (both automated `zzzz_lk_compat_*.mo` and legacy manually-maintained `zzz_lk_*.mo`) are **never** stored or modified by this repository.

## Directory Layout

```text
LKExperienceEnhancement/
  manifest.json
  README.md
  profiles/
    common/
      ime_config.xml
      gui/unbound2/mods/devs/lk/unasn/carousel/carousel.unbound
    zh_tab/
      gui/unbound2/mods/devs/lk/unasn/battle/battle_loading/tbp.unbound
    zh_kts/
      gui/unbound2/mods/devs/lk/kts/battle/aircarrier/ach.unbound
      gui/unbound2/mods/devs/lk/kts/battle/payload_progressbar.unbound
      gui/unbound2/mods/devs/lk/kts/battle/telegraph.unbound
  variants/
    age_rating/
      de.svg
      en.svg
      ja.svg
      zh_cn.svg
      zh_tw.svg
    step_2/
      de.png
      en.png
      zh_cn.png
      zh_tw.png
    game_logo/
      ja.svg
    game_logo_static/
      ja.svg
    max_qr_code/
      zh_cn.svg
```

## `manifest.json` Evaluation Order

For each target `lang_id` (`zh_cn`, `zh_tw`, `en`, `de`, `es`, `ja`, `ko`), the publisher applies rules in this order against `BuiltInMods/LKExperienceEnhancement/`:

1. **`cleanup`**: Delete each listed relative path if it exists.
2. **`profiles`**: Remove files belonging exclusively to non-matching profiles (`non_matching - matching`), then copy all files from matching profiles (`"*"` or containing `lang_id`) into `BuiltInMods/LKExperienceEnhancement/`.
3. **`files`**: For each entry `{ dest, default, overrides }`, resolve `src = overrides[lang_id] if lang_id in overrides else default` (checking key membership so explicit `null` overrides work). If `src` is `null`, delete `dest` if present; otherwise copy `src` to `dest`.
4. **Empty directory pruning**: Remove empty subdirectories left behind inside `BuiltInMods/LKExperienceEnhancement/`.

## Current Distribution Matrix

### Profiles

| Profile | Target Languages | Files |
| --- | --- | --- |
| `common` | `*` (all 7) | `ime_config.xml` (latest from `zh_cn`), `gui/unbound2/mods/devs/lk/unasn/carousel/carousel.unbound` |
| `zh_tab` | `zh_cn`, `zh_tw` | `gui/unbound2/mods/devs/lk/unasn/battle/battle_loading/tbp.unbound` |
| `zh_kts` | `zh_cn`, `zh_tw` | `gui/unbound2/mods/devs/lk/kts/battle/aircarrier/ach.unbound`, `payload_progressbar.unbound`, `telegraph.unbound` |

### Variant File Mappings (`files`)

| Destination (`BuiltInMods/LKExperienceEnhancement/...`) | `zh_cn` | `zh_tw` | `en` | `de` | `es` | `ja` | `ko` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `gui/game_loading/age_rating_icon.svg` | `zh_cn.svg` | `zh_tw.svg` | `en.svg` | `de.svg` | `en.svg` | `ja.svg` | `en.svg` |
| `gui/crew_commander/elite_academy_onboarding/step_2.png` | `zh_cn.png` | `zh_tw.png` | `en.png` | `de.png` | `en.png` | `en.png` | `en.png` |
| `gui/game_loading/game_logo.svg` | *(removed)* | *(removed)* | *(removed)* | *(removed)* | *(removed)* | `ja.svg` | *(removed)* |
| `gui/game_loading/game_logo_static.svg` | *(removed)* | *(removed)* | *(removed)* | *(removed)* | *(removed)* | `ja.svg` | *(removed)* |
| `gui/game_loading/max_qr_code.svg` | `zh_cn.svg` | *(removed)* | *(removed)* | *(removed)* | *(removed)* | *(removed)* | *(removed)* |

### Deprecated (`cleanup`)

- `gui/unbound2/mods/devs/lk/unasn/battle/ears.unbound`
- `gui/unbound2/mods/devs/lk/unasn/battle_results/rscam.unbound`

## Maintenance Guide

- **Add or update a language-specific variant**: Place the file under `variants/<group>/<lang>.<ext>` and add/update the corresponding entry in `manifest.json` under `files[].overrides` (use `null` to explicitly omit/remove a file for a language).
- **Add a shared or grouped asset**: Place it under `profiles/<profile_name>/<dest_path>`. If creating a new profile, register it under `manifest.json` `profiles` with `["*"]` or a list of language IDs.
- **Deprecate a previously distributed file**: Move/remove its source from `profiles/` or `variants/`, and add its relative destination path under `manifest.json` `cleanup` so it is removed from Live repositories on the next publish.

## Upstream `KorabliUnbound` Change Monitoring

Because game `.unbound` files can change on every patch, this repository monitors [`OpenKorabli/KorabliUnbound`](https://github.com/OpenKorabli/KorabliUnbound) and automatically opens a GitHub Issue whenever a watched upstream file changes:

- **`upstream_watch.json`**: Maps each `.unbound` mod file under `profiles/` to its upstream path (matching both `res/gui/unbound2/` and legacy `unbound2/`). Overridden `constant`/`element` definitions are auto-discovered from each local mod file via [`ub2parser`](https://pypi.org/project/ub2parser/).
- **`scripts/check_unbound_upstream.py`**: Uses `ub2parser` CST analysis to compare upstream commits, ignore pure path migrations (`unbound2/` → `res/gui/unbound2/`) as well as whitespace/newline/comment-only diffs, classify each hit as direct symbol change (`direct`) vs. other change in the same file (`file_only`), link directly to before/after upstream blobs and line ranges, and include a hidden dedup marker (`<!-- korabli-unbound-sha: <sha> -->`).
- **`.github/workflows/check-unbound-upstream.yml`**:
  - Triggered immediately via `repository_dispatch` (`korabli-unbound-updated`) from `KorabliUnbound`.
  - Runs a daily fallback check (`0 3 * * *` UTC) and supports manual `workflow_dispatch` (with optional `head_sha`, `base_sha`, and `dry_run`).
  - Automatically skips creating duplicate Issues if the commit SHA marker already exists under the `upstream-unbound` label.
- **`.github/workflows/validate.yml`**: Runs unit tests plus `ub2parser` round-trip validation of all `.unbound` files under `profiles/` on pushes and pull requests to `main`.

When adding or removing a `.unbound` file under `profiles/`, update `upstream_watch.json` in the same commit (enforced by `python -m unittest discover -s tests -v`).
