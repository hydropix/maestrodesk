"""Test helper: a name replaced on core is replaced everywhere core's code reads it.

    from tests.core_names import follow_parts
    follow_parts(core)          # once, right after core is loaded
    core.stop_worker = fake     # core and each of its parts that has this name; mock.patch.object(core, ...) too

A part (docs/architecture.md#parts-of-corepy) reads its own names, not those of core: without this, a fake set on core
alone would leave the real function in the part, which starts and stops real processes."""
import sys
import types


class _Core(types.ModuleType):
    def __setattr__(self, name, value):
        for part in self.__dict__["_followed"]:
            if name in part.__dict__:
                setattr(part, name, value)
        super().__setattr__(name, value)


def follow_parts(core):
    """The parts are those this very core has just loaded (core._replaced), even if another core is loaded later."""
    core.__dict__["_followed"] = [sys.modules[name] for name, _ in core._replaced]
    core.__class__ = _Core
    return core
