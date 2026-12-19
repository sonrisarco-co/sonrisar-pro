from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0073_lab_payment_mark')]
    operations = [
        migrations.AddField(model_name='labpaymentmark', name='fecha_pago', field=models.DateField(null=True, blank=True)),
        migrations.AddField(model_name='labpaymentmark', name='laboratorio', field=models.CharField(max_length=120, blank=True, default="")),
        migrations.AddField(model_name='labpaymentmark', name='costo', field=models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)),
        migrations.AddField(model_name='labpaymentmark', name='pendiente', field=models.BooleanField(default=False)),
    ]
