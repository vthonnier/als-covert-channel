"""Dynamic discovery and registry for luminance code generators."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from generators.base import BaseLuminanceGenerator


class GeneratorRegistry:
    """Registry maintaining available luminance code generators."""

    def __init__(self) -> None:
        self._generators: dict[str, BaseLuminanceGenerator] = {}
        self._discovered = False

    def register(
        self, generator: BaseLuminanceGenerator | type[BaseLuminanceGenerator]
    ) -> None:
        """Register a generator instance or class."""
        from generators.base import BaseLuminanceGenerator

        if isinstance(generator, type) and issubclass(
            generator, BaseLuminanceGenerator
        ):
            instance = generator()
        elif isinstance(generator, BaseLuminanceGenerator):
            instance = generator
        else:
            raise TypeError(f"Expected BaseLuminanceGenerator, got {type(generator)}")

        self._generators[instance.id] = instance

    def get(self, generator_id: str) -> BaseLuminanceGenerator | None:
        """Get a registered generator by its ID."""
        self.discover()
        return self._generators.get(generator_id)

    def list_all(self) -> list[BaseLuminanceGenerator]:
        """Return all registered generators."""
        self.discover()
        return list(self._generators.values())

    def list_info(self) -> list[dict]:
        """Return serialized info for all registered generators."""
        return [gen.get_info() for gen in self.list_all()]

    def discover(self, force: bool = False) -> None:
        """Automatically scan and import all generator modules in the generators package."""
        if self._discovered and not force:
            return

        from generators.base import BaseLuminanceGenerator

        package_dir = Path(__file__).resolve().parent
        for module_info in pkgutil.iter_modules([str(package_dir)]):
            module_name = module_info.name
            if module_name in ("base", "registry", "cli", "__init__"):
                continue

            try:
                full_module_name = f"generators.{module_name}"
                module = importlib.import_module(full_module_name)

                # Inspect module for any subclasses of BaseLuminanceGenerator
                for _, obj in inspect.getmembers(module, inspect.isclass):
                    if (
                        issubclass(obj, BaseLuminanceGenerator)
                        and obj is not BaseLuminanceGenerator
                        and not inspect.isabstract(obj)
                    ):
                        try:
                            self.register(obj)
                        except Exception as e:
                            print(f"[!] Failed to register generator class {obj}: {e}")
            except Exception as e:
                print(f"[!] Could not import generator module '{module_name}': {e}")

        self._discovered = True


# Global singleton instance
_registry_instance: GeneratorRegistry | None = None


def get_registry() -> GeneratorRegistry:
    """Obtain or initialize the global GeneratorRegistry."""
    global _registry_instance
    if _registry_instance is None:
        _registry_instance = GeneratorRegistry()
        _registry_instance.discover()
    return _registry_instance
