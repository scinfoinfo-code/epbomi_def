from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('AppInvite', '0031_ministereauseineglise_pasteur_tete'),
    ]

    operations = [
        migrations.RemoveField(model_name='ministereauseineglise', name='email'),
        migrations.RemoveField(model_name='ministereauseineglise', name='agepst'),
        migrations.RemoveField(model_name='ministereauseineglise', name='sexe'),
    ]
