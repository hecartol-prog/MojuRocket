from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel

from app.models.specs import CostBenchmark


class ManufacturingProcess(ABC):
    process_code: str
    display_name: str
    spec_model: type[BaseModel]

    @abstractmethod
    def calculate_reference_cost(self, spec: BaseModel, analysis: dict[str, Any] | None = None) -> CostBenchmark:
        raise NotImplementedError
