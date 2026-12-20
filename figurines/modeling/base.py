"""What turns a customer's photos into a 3D model.

A future AI provider (Tripo, Meshy) implements ModelProvider:

- `start()` submits the photos and returns the provider's task ID straight away. Photos can be
  handed over as links: `photo.image.url` is a signed address that works for five minutes.
- `check()` asks how the task is doing. While a task is running, the order page calls it every
  10 seconds through `status.json`, so no background worker is needed. When the model is done,
  `check()` saves it in private storage (`uploads.storage.private_files`), sets the request's
  `preview_glb`, and returns READY. Staff still look at it before they mark the preview ready.
- If the provider can call a webhook, add a view that finds the request by `ai_task_id`, verifies
  the signature, and calls `refresh_model_task()`.
"""

from dataclasses import dataclass
from typing import Protocol

from figurines.models import CustomRequest


@dataclass(frozen=True)
class ModelTask:
    status: str  # a CustomRequest.AIStatus
    task_id: str = ""


class ModelProvider(Protocol):
    name: str

    def start(self, custom_request: CustomRequest) -> ModelTask: ...

    def check(self, custom_request: CustomRequest) -> ModelTask: ...
