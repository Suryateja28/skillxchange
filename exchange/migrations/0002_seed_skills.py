from django.db import migrations


STARTER_SKILLS = [
    ("Python", "Technology"),
    ("JavaScript", "Technology"),
    ("Web development", "Technology"),
    ("UI/UX design", "Design"),
    ("Graphic design", "Design"),
    ("Public speaking", "Communication"),
    ("Academic writing", "Writing"),
    ("Creative writing", "Writing"),
    ("Mathematics", "Academics"),
    ("Excel", "Productivity"),
    ("Photography", "Creative arts"),
    ("Video editing", "Creative arts"),
    ("Spanish", "Languages"),
    ("Guitar", "Music"),
]


def add_starter_skills(apps, schema_editor):
    Skill = apps.get_model("exchange", "Skill")
    for name, category in STARTER_SKILLS:
        Skill.objects.get_or_create(name=name, defaults={"category": category})


class Migration(migrations.Migration):
    dependencies = [("exchange", "0001_initial")]

    operations = [migrations.RunPython(add_starter_skills, migrations.RunPython.noop)]
