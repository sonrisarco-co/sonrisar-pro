from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0071_replacements')]
    operations = [
        migrations.AddField(model_name='prosthesis', name='cita_origen',
            field=models.OneToOneField('core.appointment', null=True, blank=True,
                on_delete=models.SET_NULL, related_name='protesis_agenda', editable=False)),
    ]
