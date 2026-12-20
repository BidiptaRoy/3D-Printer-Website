from figurines.models import CustomRequest

from .base import ModelTask


class ManualProvider:
    """A person makes the model and uploads it in the dashboard. There's no task to wait for."""

    name = "manual"

    def start(self, custom_request: CustomRequest) -> ModelTask:
        return ModelTask(CustomRequest.AIStatus.MANUAL)

    def check(self, custom_request: CustomRequest) -> ModelTask:
        return ModelTask(CustomRequest.AIStatus.MANUAL)
