"""ThesisTopic becomes ThesisProposal, and records its last step.

Only the names in the code change: the tables and the column keep theirs, so
the rename itself does nothing to the database.
"""
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


def last_step_from_created(apps, schema_editor):
    # Nothing recorded when the existing proposals were acted on.
    apps.get_model('academic_procedures', 'ThesisProposal').objects.update(
        updated_at=models.F('created_at'))


class Migration(migrations.Migration):

    dependencies = [
        ('academic_procedures', '0067_scholar_defence'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(state_operations=[
            migrations.RenameModel('ThesisTopic', 'ThesisProposal'),
            migrations.AlterModelTable('ThesisProposal', 'academic_procedures_thesistopic'),
            migrations.RenameModel('ThesisTopicChangeRequest', 'ThesisProposalChangeRequest'),
            migrations.AlterModelTable(
                'ThesisProposalChangeRequest', 'academic_procedures_thesistopicchangerequest'),
            migrations.RenameField('ThesisRegistration', 'thesis_topic', 'thesis_proposal'),
            migrations.AlterField(
                'ThesisRegistration', 'thesis_proposal',
                models.ForeignKey(
                    blank=True, db_column='thesis_topic_id', null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='thesis_registrations', to='academic_procedures.thesisproposal')),
        ]),
        migrations.AddField(
            'ThesisProposal', 'updated_at',
            models.DateTimeField(auto_now=True, default=django.utils.timezone.now),
            preserve_default=False),
        migrations.RunPython(last_step_from_created, migrations.RunPython.noop, elidable=True),
    ]
