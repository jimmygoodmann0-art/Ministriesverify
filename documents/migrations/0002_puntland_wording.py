from django.db import migrations

# The header, stamp and letter line say just "Puntland". Only the old built-in wording is replaced;
# anything staff typed themselves stays as it is. PDFs that were already issued do not change.
DROP = {"EE SOOMAALIYA"}
SWAP = {
    "PUNTLAND STATE OF SOMALIA": "PUNTLAND GOVERNMENT",
    "DOWLADDA PUNTLAND EE SOOMAALIYA": "DOWLADDA PUNTLAND",
    "Puntland State of Somalia": "Puntland",
}


def reword(config):
    out = {}
    for key, value in (config or {}).items():
        if key in ("header_left", "header_right") and isinstance(value, list):
            value = [SWAP.get(line, line) for line in value if line not in DROP]
        elif key in ("stamp_top", "stamp_bottom", "letter_subtitle") and isinstance(value, str):
            value = SWAP.get(value, value)
        out[key] = value
    return out


def forwards(apps, schema_editor):
    for dt in apps.get_model("documents", "DocumentType").objects.all():
        config = reword(dt.layout_config)
        if config != (dt.layout_config or {}):
            dt.layout_config = config
            dt.save(update_fields=["layout_config"])


class Migration(migrations.Migration):
    dependencies = [("documents", "0001_initial")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
