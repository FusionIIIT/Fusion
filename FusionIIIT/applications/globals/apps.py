from django.apps import AppConfig


class GlobalsConfig(AppConfig):
    name = 'applications.globals'

    def ready(self):
        # Name every database connection (fusion_web / fusion_cmd:<command>) for the
        # System Admin's data-change audit. Here, not in a middleware: manage.py
        # commands never load middleware.
        from django.db.backends.signals import connection_created

        from Fusion.audit import tag_connection

        connection_created.connect(tag_connection, dispatch_uid="fusion_audit_tag_connection")
