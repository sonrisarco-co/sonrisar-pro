from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0070_patient_credit_transfer')]
    operations = [
        migrations.CreateModel(name='LinkedReceipt', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('presupuesto', models.ForeignKey('core.budget', on_delete=models.PROTECT)),
            ('pago_id', models.PositiveBigIntegerField(unique=True)),
            ('fecha', models.CharField(max_length=30)),
            ('monto', models.DecimalField(max_digits=10, decimal_places=2)),
            ('concepto', models.TextField()),
            ('usuario', models.CharField(max_length=150)),
            ('creado', models.DateTimeField(auto_now_add=True)),
        ]),
        migrations.CreateModel(name='Replacement', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('item', models.OneToOneField('core.budgetitem', on_delete=models.PROTECT)),
            ('origen', models.ForeignKey('core.appointment', on_delete=models.PROTECT, related_name='sustituciones_origen')),
            ('destino', models.OneToOneField('core.appointment', on_delete=models.PROTECT)),
            ('protesis', models.OneToOneField('core.prosthesis', on_delete=models.PROTECT, null=True, blank=True)),
            ('bruto', models.DecimalField(max_digits=10, decimal_places=2)),
            ('credito', models.DecimalField(max_digits=10, decimal_places=2)),
            ('motivo', models.CharField(max_length=240)),
            ('usuario', models.CharField(max_length=150)),
            ('creado', models.DateTimeField(auto_now_add=True)),
        ]),
    ]
