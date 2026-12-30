from django.apps import AppConfig

class JobsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'jobs'

    def ready(self):
        from django.db.models.signals import post_save
        from .match_metrics import attribute_action
        post_save.connect(attribute_action, sender="jobs.JobApplication", dispatch_uid="match_metrics_action")
