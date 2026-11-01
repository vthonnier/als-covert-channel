"""Dynamic registries for preprocessors and decoders."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from pathlib import Path

from receivers.base import BaseDecoder, BasePreprocessor


class PreprocessorRegistry:
    """Registry maintaining available time-series preprocessors."""

    def __init__(self) -> None:
        self._preprocessors: dict[str, type[BasePreprocessor]] = {}
        self._instances: dict[str, BasePreprocessor] = {}
        self._discovered = False

    def register(self, cls: type[BasePreprocessor]) -> None:
        if (
            inspect.isclass(cls)
            and issubclass(cls, BasePreprocessor)
            and cls is not BasePreprocessor
        ):
            instance = cls()
            self._preprocessors[instance.id] = cls
            self._instances[instance.id] = instance

    def get(self, preprocessor_id: str) -> BasePreprocessor | None:
        self.discover()
        return self._instances.get(preprocessor_id)

    def get_class(self, preprocessor_id: str) -> type[BasePreprocessor] | None:
        self.discover()
        return self._preprocessors.get(preprocessor_id)

    def list_all(self) -> list[BasePreprocessor]:
        self.discover()
        return list(self._instances.values())

    def list_info(self) -> list[dict]:
        return [p.get_info() for p in self.list_all()]

    def discover(self, force: bool = False) -> None:
        if self._discovered and not force:
            return

        pkg_dir = Path(__file__).resolve().parent / "preprocessors"
        if pkg_dir.exists():
            for module_info in pkgutil.iter_modules([str(pkg_dir)]):
                module_name = module_info.name
                if module_name.startswith("_"):
                    continue
                try:
                    full_name = f"receivers.preprocessors.{module_name}"
                    module = importlib.import_module(full_name)
                    for _, obj in inspect.getmembers(module, inspect.isclass):
                        if (
                            issubclass(obj, BasePreprocessor)
                            and obj is not BasePreprocessor
                            and not inspect.isabstract(obj)
                        ):
                            self.register(obj)
                except Exception as e:
                    print(f"[!] Could not import preprocessor '{module_name}': {e}")

        self._discovered = True


class DecoderRegistry:
    """Registry maintaining available optical decoders."""

    def __init__(self) -> None:
        self._decoders: dict[str, type[BaseDecoder]] = {}
        self._instances: dict[str, BaseDecoder] = {}
        self._discovered = False

    def register(self, cls: type[BaseDecoder]) -> None:
        if (
            inspect.isclass(cls)
            and issubclass(cls, BaseDecoder)
            and cls is not BaseDecoder
        ):
            instance = cls()
            self._decoders[instance.id] = cls
            self._instances[instance.id] = instance

    def get(self, decoder_id: str) -> BaseDecoder | None:
        self.discover()
        return self._instances.get(decoder_id)

    def get_class(self, decoder_id: str) -> type[BaseDecoder] | None:
        self.discover()
        return self._decoders.get(decoder_id)

    def list_all(self) -> list[BaseDecoder]:
        self.discover()
        return list(self._instances.values())

    def list_info(self) -> list[dict]:
        return [d.get_info() for d in self.list_all()]

    def discover(self, force: bool = False) -> None:
        if self._discovered and not force:
            return

        pkg_dir = Path(__file__).resolve().parent / "decoders"
        if pkg_dir.exists():
            for module_info in pkgutil.iter_modules([str(pkg_dir)]):
                module_name = module_info.name
                if module_name.startswith("_"):
                    continue
                try:
                    full_name = f"receivers.decoders.{module_name}"
                    module = importlib.import_module(full_name)
                    for _, obj in inspect.getmembers(module, inspect.isclass):
                        if (
                            issubclass(obj, BaseDecoder)
                            and obj is not BaseDecoder
                            and not inspect.isabstract(obj)
                        ):
                            self.register(obj)
                except Exception as e:
                    print(f"[!] Could not import decoder '{module_name}': {e}")

        self._discovered = True


_preprocessor_registry: PreprocessorRegistry | None = None
_decoder_registry: DecoderRegistry | None = None


def get_preprocessor_registry() -> PreprocessorRegistry:
    global _preprocessor_registry
    if _preprocessor_registry is None:
        _preprocessor_registry = PreprocessorRegistry()
        _preprocessor_registry.discover()
    return _preprocessor_registry


def get_decoder_registry() -> DecoderRegistry:
    global _decoder_registry
    if _decoder_registry is None:
        _decoder_registry = DecoderRegistry()
        _decoder_registry.discover()
    return _decoder_registry
