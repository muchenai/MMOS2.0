"""归并历史图，只对齐模型状态；两张真实序列表及计数原样保留。

0026_customer_number_sequence 从 b87d14c 原样恢复，不能改名或冒充 0027。
两条分支曾用同一个模型名创建不同表，state 合并顺序不能作为数据迁移。
重建的只是 Django state；数据库没有 DeleteModel/CreateModel 操作。
旧表保留作历史存储，不新增运行时模型，不复制或推高任何编号计数。
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0026_customer_number_sequence"),
        ("annotation", "0045_merge_current_basics_permissions"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.DeleteModel(name="CustomerNumberSequence"),
                migrations.CreateModel(
                    name="CustomerNumberSequence",
                    fields=[
                        ("key", models.CharField(max_length=16, primary_key=True, serialize=False)),
                        ("customer_code_value", models.PositiveBigIntegerField(default=0)),
                        ("project_prefix_value", models.PositiveBigIntegerField(default=0)),
                    ],
                    options={"db_table": "annotation_customer_identifier_sequence"},
                ),
            ],
        ),
    ]
