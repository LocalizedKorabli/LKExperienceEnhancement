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
