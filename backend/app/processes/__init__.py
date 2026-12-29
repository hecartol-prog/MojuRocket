from app.processes.base import ManufacturingProcess
from app.processes.injection_mold import PROCESS as INJECTION_MOLD
from app.models.specs import CostBenchmark
from pydantic import BaseModel
from typing import Any

_REGISTRY: dict[str, ManufacturingProcess] = {}


def register_process(process: ManufacturingProcess) -> ManufacturingProcess:
    _REGISTRY[process.process_code] = process
    return process


register_process(INJECTION_MOLD)


def get_process(process_code: str) -> ManufacturingProcess:
    if process_code not in _REGISTRY:
        raise KeyError(f"Manufacturing process '{process_code}' is not registered.")
    return _REGISTRY[process_code]


def list_processes() -> list[str]:
    return list(_REGISTRY.keys())


def calculate_reference_cost(
    process_code: str,
    spec: BaseModel,
    analysis: dict[str, Any] | None = None,
) -> CostBenchmark:
    return get_process(process_code).calculate_reference_cost(spec, analysis)
