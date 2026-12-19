from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0072_protesis_agenda')]
    operations = [
        migrations.CreateModel(name='LabPaymentMark', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('protesis', models.ForeignKey('core.prosthesis', on_delete=models.CASCADE, related_name='marcas_laboratorio')),
            ('pagada', models.BooleanField()),
            ('usuario', models.CharField(max_length=150)),
            ('fecha', models.DateTimeField(auto_now_add=True)),
        ], options={'ordering': ['-id']}),
    ]
