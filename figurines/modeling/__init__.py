"""Photo to 3D model. Which provider does it is settings.MODEL_PROVIDER."""

import logging

from django.conf import settings
from django.utils import timezone
from django.utils.module_loading import import_string

from figurines.models import CustomRequest

from .base import ModelProvider, ModelTask

logger = logging.getLogger(__name__)

PROVIDERS = {"manual": "figurines.modeling.manual.ManualProvider"}


def get_model_provider() -> ModelProvider:
    return import_string(PROVIDERS[settings.MODEL_PROVIDER])()


def generate_model_from_photo(custom_request: CustomRequest) -> ModelTask:
    """Start making the model. Called once the deposit is paid. A provider that fails leaves the
    request marked Failed for staff to model by hand; it never affects the order."""
    provider = get_model_provider()
    try:
        task = provider.start(custom_request)
    except Exception:
        logger.exception("Model provider %s couldn't start.", provider.name)
        task = ModelTask(CustomRequest.AIStatus.FAILED)
    _save(custom_request, task, ai_provider=provider.name)
    return task


def refresh_model_task(custom_request: CustomRequest) -> None:
    """Ask about a running task, and save what's new. Does nothing when none is running."""
    if custom_request.ai_status != CustomRequest.AIStatus.RUNNING:
        return
    try:
        task = get_model_provider().check(custom_request)
    except Exception:  # try again on the next poll
        logger.exception("Couldn't check a model task.")
        return
    if task.status != custom_request.ai_status:
        _save(custom_request, task)


def _save(custom_request: CustomRequest, task: ModelTask, **extra) -> None:
    """Only the task's own fields, so a status change made meanwhile isn't overwritten."""
    fields = {"ai_status": task.status, "updated_at": timezone.now(), **extra}
    if task.task_id:
        fields["ai_task_id"] = task.task_id
    CustomRequest.objects.filter(pk=custom_request.pk).update(**fields)
    custom_request.refresh_from_db(fields=fields)
