# Starter venue types with icons

15 common venue types, each with an icon. The icons were drawn for this project (simple SVG line
icons), so they are free to use, edit and ship in the apps. No attribution needed.

| File | What |
|---|---|
| `venue_types.json` | the 15 create bodies for `POST /api/v1/admin/catalog/venue-types/create/` |
| `add_venue_types.py` | adds all 15 through the admin API in one go (skips names already there) |
| `icons/*.svg` | vector icons, 64x64 view box, purple `#7C3AED` (change the stroke colour if you like) |
| `png/*.png` | the same icons as 256x256 PNG with a transparent background |
| `preview.png` | all icons on one sheet |

## How the icon is linked

`VenueType.icon` is a text field (max 100), the same as for categories and event types. It holds an
icon **name**, e.g. `"banquet_hall"`. The apps bundle the files and show `icons/<icon>.svg`
(or `png/<icon>.png`). In Flutter: put them in `assets/venue_types/` and list that folder in `pubspec.yaml`.

## Add them

Server running, then from this folder:

```
python add_venue_types.py --url http://127.0.0.1:8000 --email <your admin email>
```

Or add them one by one from the admin panel / Postman with the bodies in `venue_types.json`.
Rename, reorder, hide (`is_active=false`) or delete any of them afterwards like any venue type.
