from django.db import migrations, models
from django.db.models.functions import Upper


class Migration(migrations.Migration):
    dependencies = [("annotation", "0118_acceptance_company_finance")]

    operations = [
        migrations.RemoveConstraint(
            model_name="customercompany", name="company_taxpayer_normalized_uq"
        ),
        migrations.AddConstraint(
            model_name="customercompany",
            constraint=models.UniqueConstraint(
                Upper(
                    models.Func(
                        "taxpayer_id",
                        models.Value(
                            " \t\n\r\v\f\x1c\x1d\x1e\x1f\x85\xa0\u1680\u2000\u2001\u2002"
                            "\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029"
                            "\u202f\u205f\u3000"
                        ),
                        function="BTRIM",
                    )
                ),
                name="company_taxpayer_normalized_uq",
            ),
        ),
    ]
