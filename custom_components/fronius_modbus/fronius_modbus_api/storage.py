"""The storage as the integration controls it: an extended mode over the SunSpec 124 registers.

SunSpec 124 knows four control modes and two signed percent rates. The
integration exposes eight "extended" modes on top (charge from grid, block
discharging, ...), each a fixed combination of mode and rates. The device
cannot name the extended mode, so it is re-derived from the registers on
every poll; a written mode is only held over the few polls the device needs
to apply it. A mode at 0 W shares its registers with a block mode; across a
restart it is kept only while the registers hold exactly what a poll showed.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from enum import IntEnum
import logging
from typing import Any

from .exceptions import ControlRefused, ControlUnavailable
from .sunspec_models import Storage
from .writes import register_value, registers_holding, written_value

_LOGGER = logging.getLogger(__name__)

FULL_RATE_PCT = 100.0
# Polls a set_mode() may stay unconfirmed before the device's registers win.
MODE_WRITE_GRACE_POLLS = 3
SOC_MINIMUM_LOWEST = 5
SOC_MINIMUM_HIGHEST = 100
MODE_AUTO, MODE_CHARGE, MODE_DISCHARGE, MODE_CHARGE_AND_DISCHARGE = 0, 1, 2, 3


class ExtendedMode(IntEnum):
    """The eight modes the integration exposes, each a fixed SunSpec mode/rate combination."""

    AUTO = 0
    PV_CHARGE_LIMIT = 1
    DISCHARGE_LIMIT = 2
    CHARGE_AND_DISCHARGE_LIMIT = 3
    CHARGE_FROM_GRID = 4
    DISCHARGE_TO_GRID = 5
    BLOCK_DISCHARGING = 6
    BLOCK_CHARGING = 7


# extended mode -> (StorCtl_Mod, InWRte %, OutWRte %); a grid mode is entered at 0 W.
_MODE_TABLE: dict[ExtendedMode, tuple[int, float, float]] = {
    ExtendedMode.AUTO: (MODE_AUTO, FULL_RATE_PCT, FULL_RATE_PCT),
    ExtendedMode.PV_CHARGE_LIMIT: (MODE_CHARGE, FULL_RATE_PCT, FULL_RATE_PCT),
    ExtendedMode.DISCHARGE_LIMIT: (MODE_DISCHARGE, FULL_RATE_PCT, FULL_RATE_PCT),
    ExtendedMode.CHARGE_AND_DISCHARGE_LIMIT: (
        MODE_CHARGE_AND_DISCHARGE,
        FULL_RATE_PCT,
        FULL_RATE_PCT,
    ),
    ExtendedMode.CHARGE_FROM_GRID: (MODE_DISCHARGE, FULL_RATE_PCT, 0.0),
    ExtendedMode.DISCHARGE_TO_GRID: (MODE_CHARGE, 0.0, FULL_RATE_PCT),
    ExtendedMode.BLOCK_DISCHARGING: (MODE_CHARGE_AND_DISCHARGE, FULL_RATE_PCT, 0.0),
    ExtendedMode.BLOCK_CHARGING: (MODE_CHARGE_AND_DISCHARGE, 0.0, FULL_RATE_PCT),
}
CHARGE_LIMIT_MODES = {
    ExtendedMode.PV_CHARGE_LIMIT,
    ExtendedMode.CHARGE_AND_DISCHARGE_LIMIT,
    ExtendedMode.BLOCK_DISCHARGING,
}
DISCHARGE_LIMIT_MODES = {
    ExtendedMode.DISCHARGE_LIMIT,
    ExtendedMode.CHARGE_AND_DISCHARGE_LIMIT,
    ExtendedMode.BLOCK_CHARGING,
}
_IMAGE_FIELDS = ("stor_ctl_mod", "in_w_rte", "out_w_rte")
# The rate each grid mode leaves to the user, as its grid power.
_GRID_POWER_FIELDS = {
    ExtendedMode.CHARGE_FROM_GRID: "out_w_rte",
    ExtendedMode.DISCHARGE_TO_GRID: "in_w_rte",
}


def _effective_rates(mode: int, in_rate: float, out_rate: float) -> tuple[float, float]:
    """The rates the device applies: one StorCtl_Mod keeps off limits nothing.

    StorCtl_Mod is a bitfield, bit 0 switching InWRte on and bit 1 OutWRte. The
    device ignores the other rate (measured on a GEN24, fw 1.42.9-1), and
    another controller such as evcc leaves it at whatever was written last.
    """
    if not mode & MODE_CHARGE:
        in_rate = FULL_RATE_PCT
    if not mode & MODE_DISCHARGE:
        out_rate = FULL_RATE_PCT
    return in_rate, out_rate


def _derive_extended_mode(mode: int, in_rate: float, out_rate: float) -> ExtendedMode:
    if mode == MODE_AUTO:
        return ExtendedMode.AUTO
    # A negative rate is the grid modes' signature and must win over the
    # plain charge/discharge branches: forced discharge after a restart read
    # as a PV charge limit.
    if out_rate < 0:
        return ExtendedMode.CHARGE_FROM_GRID
    if in_rate < 0:
        return ExtendedMode.DISCHARGE_TO_GRID
    if mode in (MODE_CHARGE, MODE_CHARGE_AND_DISCHARGE) and in_rate == 0:
        return ExtendedMode.BLOCK_CHARGING
    if mode == MODE_CHARGE:
        return ExtendedMode.PV_CHARGE_LIMIT
    if out_rate == 0:
        return ExtendedMode.BLOCK_DISCHARGING
    if mode == MODE_DISCHARGE:
        return ExtendedMode.DISCHARGE_LIMIT
    return ExtendedMode.CHARGE_AND_DISCHARGE_LIMIT


def _registers_fit(
    extended_mode: ExtendedMode, mode: int, in_rate: float, out_rate: float
) -> bool:
    """Whether the registers can still mean ``extended_mode`` on its own base mode.

    The grid modes leave one rate to the user, so several register images
    map to the same extended mode; a plain re-derivation would flip between
    them (Charge from Grid at 0 W reads exactly like Block Discharging).
    """
    expected_mode, expected_in, expected_out = _MODE_TABLE[extended_mode]
    if mode != expected_mode:
        return False
    if extended_mode is ExtendedMode.CHARGE_FROM_GRID:
        return in_rate == expected_in and out_rate <= 0
    if extended_mode is ExtendedMode.DISCHARGE_TO_GRID:
        return out_rate == expected_out and in_rate <= 0
    charge_free = extended_mode in CHARGE_LIMIT_MODES
    discharge_free = extended_mode in DISCHARGE_LIMIT_MODES
    in_fits = in_rate >= 0 if charge_free else in_rate == expected_in
    out_fits = out_rate >= 0 if discharge_free else out_rate == expected_out
    return in_fits and out_fits


type _Image = tuple[int, float, float]


def _is_rate(value: object) -> bool:
    if not isinstance(value, int | float) or isinstance(value, bool):
        return False
    return -FULL_RATE_PCT <= value <= FULL_RATE_PCT


def _kept_from(saved: object) -> tuple[ExtendedMode, _Image] | None:
    """The mode and register image saved() wrote, or None for anything else."""
    if not isinstance(saved, Mapping):
        return None
    name, image = saved.get("mode"), saved.get("image")
    if not isinstance(name, str) or name not in ExtendedMode.__members__:
        return None
    if not isinstance(image, list | tuple) or len(image) != len(_IMAGE_FIELDS):
        return None
    mode, in_rate, out_rate = image
    if type(mode) is not int or not (_is_rate(in_rate) and _is_rate(out_rate)):
        return None
    return ExtendedMode[name], (mode, float(in_rate), float(out_rate))


def _record(mode: ExtendedMode, image: _Image) -> dict[str, Any]:
    return {"mode": mode.name, "image": list(image)}


def _kept_mode_unverified() -> ControlUnavailable:
    return ControlUnavailable(
        "storage_mode_unverified",
        "The storage registers could not be read to confirm the storage mode "
        "kept across the restart",
    )


def _mode_left() -> ControlRefused:
    return ControlRefused(
        "storage_mode_left",
        "The inverter is no longer in the selected storage mode; select it again",
    )


def _negative_share(rate: float) -> float:
    """How far ``rate`` is below 0, as a positive percent.

    A negation turned a rate of 0 into -0.0, which a number showed as -0.0 W.
    """
    return abs(min(rate, 0.0))


def _watts_to_percent(watts: float, maximum_w: float) -> float:
    if maximum_w <= 0:
        return 0.0
    return max(-FULL_RATE_PCT, min(FULL_RATE_PCT, watts / maximum_w * FULL_RATE_PCT))


class StorageControl:
    """Reads the mode off the storage component and writes the sequences behind each mode."""

    def __init__(
        self, storage: Storage, *, max_charge_rate_w: float, max_discharge_rate_w: float
    ) -> None:
        """Bind to an already-updated storage component; call sync_from_device() next."""
        self._storage = storage
        self.max_charge_rate_w = max_charge_rate_w
        self.max_discharge_rate_w = max_discharge_rate_w
        self._extended_mode: ExtendedMode | None = None
        # Polls that did not confirm the last set_mode() yet; a write the
        # device silently refused must not be reported as done forever
        # (issue 127), so the device wins after MODE_WRITE_GRACE_POLLS.
        self._unconfirmed_polls: int | None = None
        # Two automations firing together must not interleave mode and rate writes.
        self._write_lock = asyncio.Lock()
        # InWRte and OutWRte as Home Assistant last wrote them, as the
        # registers hold them: the owner of an image two modes share.
        self._written: dict[str, float] = {}
        # The image of the first full read, until a read shows another one or
        # Home Assistant writes: the only image a mode kept across a restart
        # may claim (issue 187). A 0 W that returns after a change may be
        # another controller's hold.
        self._start_image: _Image | None = None
        # A mode kept across a restart that came before the first full read.
        self._waiting: tuple[ExtendedMode, _Image] | None = None
        # The mode and image the poll confirming Home Assistant's last write
        # showed: what saved() keeps. A write, or another image in a poll or
        # a live read, ends it for good; a 0 W that returns may be another
        # controller's hold.
        self._evidence: tuple[ExtendedMode, _Image] | None = None
        # Whether the last write went through and no poll settled it yet:
        # a write that failed may have left anything, so only then may a
        # poll leave evidence.
        self._confirmable = False

    def saved(self) -> dict[str, Any] | None:
        """The mode to keep across a restart, with the registers a poll showed it on.

        Only a mode whose registers another mode shares needs keeping; the
        registers name every other one on their own. None for anything but
        the image the poll confirming the last write showed, unchanged since;
        a write ends it before it starts. A mode kept for the first full read
        is kept as it came.
        """
        # The coordinator judges the storage after the whole poll, and a part
        # read after it may fail: the newest read counts as seen here.
        cached = self._applied_image
        if cached is not None:
            self._observe(cached)
        if self._extended_mode is None:
            return self._saved_waiting(cached)
        if self._evidence is None:
            return None
        return _record(*self._evidence)

    def _saved_waiting(self, cached: _Image | None) -> dict[str, Any] | None:
        """A mode kept for the first full read; a read that differs ends it."""
        waiting = self._waiting
        if waiting is not None and cached not in (None, waiting[1]):
            self._waiting = None
        if self._waiting is None:
            return None
        return _record(*self._waiting)

    def restore(self, saved: object) -> None:
        """Take back what saved() kept, if the first full read showed exactly its registers.

        Judged once: a mode chosen since the start, or any change the polls
        showed, leaves the mode to the registers.
        """
        kept = _kept_from(saved)
        if kept is None:
            return
        if self._extended_mode is None:
            self._waiting = kept
            return
        self._take_back(*kept)

    def _take_back(self, mode: ExtendedMode, image: _Image) -> None:
        if image != self._start_image or not _registers_fit(mode, *image):
            return
        self._extended_mode = mode
        self._unconfirmed_polls = None
        self._written = {"in_w_rte": image[1], "out_w_rte": image[2]}
        self._evidence = (mode, image)

    @property
    def _holds_a_kept_mode(self) -> bool:
        """Whether the mode rests on rates kept across a restart, not on a write since."""
        return self._start_image is not None and bool(self._written)

    def _leave_the_start(self) -> bool:
        """End what the first full read allowed; True when a kept mode lost its rates."""
        kept = self._holds_a_kept_mode
        if kept:
            self._written = {}
        self._start_image = None
        return kept

    def _see(self, image: _Image) -> bool:
        """A read showed ``image``; True when that ended a mode kept across a restart."""
        if self._evidence is not None and image != self._evidence[1]:
            self._evidence = None
        if self._start_image is None or image == self._start_image:
            return False
        return self._leave_the_start()

    def _yield_a_kept_mode(self, image: _Image) -> None:
        """A kept mode that lost its rates outside a poll: the registers name the mode."""
        self._extended_mode = _derive_extended_mode(*image)
        self._unconfirmed_polls = None

    def _observe(self, image: _Image) -> None:
        """A read outside a poll showed ``image``."""
        if self._see(image):
            self._yield_a_kept_mode(image)

    def _begin_a_write(self) -> None:
        """A write may reach the device even when it fails: nothing seen before it confirms it."""
        self._evidence = None
        self._confirmable = False
        # A kept mode still holds here only while every read showed the start.
        start = self._start_image
        if self._leave_the_start() and start is not None:
            self._yield_a_kept_mode(start)

    def _settle_a_write(self, image: _Image) -> None:
        """The poll that shows a write in place: the only one that leaves evidence for saved()."""
        # Registers that hold the selected mode but read as another one hold
        # exactly the rates Home Assistant wrote (_holds_selected).
        shared = _derive_extended_mode(*image) is not self.extended_mode
        if self._confirmable and shared:
            self._evidence = (self.extended_mode, image)
        self._confirmable = False
        self._unconfirmed_polls = None

    def sync_from_device(self) -> None:
        """Reconcile the extended mode with the registers of the last poll.

        The registers are the truth: a mode the device changed on its own
        (schedule, restart, another controller) replaces the chosen one. A
        register image that still fits the chosen mode keeps it, because the
        grid modes share images with the block modes.

        A poll that runs while a write holds the lock judges nothing: the
        write was admitted for the mode chosen, and the next poll sees the
        registers it left.
        """
        if self._write_lock.locked():
            return
        image = self._applied_image
        if image is None:
            return
        mode, in_rate, out_rate = image
        derived = _derive_extended_mode(mode, in_rate, out_rate)
        if self._extended_mode is None:
            self._extended_mode = derived
            self._start_image = image
            waiting, self._waiting = self._waiting, None
            if waiting is not None:
                self._take_back(*waiting)
            return
        self._see(image)
        if self._holds_selected(self.extended_mode, mode, in_rate, out_rate):
            self._settle_a_write(image)
            return
        if self._unconfirmed_polls is not None:
            self._unconfirmed_polls += 1
            if self._unconfirmed_polls < MODE_WRITE_GRACE_POLLS:
                return
            _LOGGER.warning(
                "The inverter did not take storage mode %s; it reports %s",
                self._extended_mode.name,
                derived.name,
            )
        else:
            # Normal with a second controller such as evcc, which switches
            # many times a day; the select's history keeps every change.
            _LOGGER.info(
                "Storage mode changed outside Home Assistant: %s -> %s",
                self._extended_mode.name,
                derived.name,
            )
        self._extended_mode = derived
        self._unconfirmed_polls = None
        self._written = {}

    def _holds_selected(
        self, selected: ExtendedMode, mode: int, in_rate: float, out_rate: float
    ) -> bool:
        """Whether an image, as the device applies it, is the selected mode's.

        An image that derives to it is. One that only fits it is shared with
        another mode at a rate of 0 (PV Charge Limit at 0 W reads as Block
        Charging), and is the selected mode's only while it holds the rates
        Home Assistant wrote: evcc's hold charge writes the same registers
        (callifo 141). Nothing written or kept since a restart: the registers
        decide.
        """
        # Another controller may write the same mode on another base mode
        # (evcc holds with StorCtl_Mod 2 where this integration writes 3).
        if _derive_extended_mode(mode, in_rate, out_rate) is selected:
            return True
        if not _registers_fit(selected, mode, in_rate, out_rate):
            return False
        return self._written == {"in_w_rte": in_rate, "out_w_rte": out_rate}

    @property
    def extended_mode(self) -> ExtendedMode:
        """The extended mode as the device confirms it, or the one just written."""
        return ExtendedMode.AUTO if self._extended_mode is None else self._extended_mode

    @property
    def control_mode(self) -> int | None:
        """The SunSpec mode, normalised the way the sensor always showed it."""
        image = self._applied_image
        if image is None:
            return None
        mode, in_rate, out_rate = image
        if out_rate < 0 or (
            mode == MODE_DISCHARGE and self._storage.cha_gri_set == 1 and out_rate == 0
        ):
            return MODE_CHARGE
        if in_rate < 0 or (
            mode == MODE_CHARGE
            and self.extended_mode is ExtendedMode.DISCHARGE_TO_GRID
            and in_rate == 0
        ):
            return MODE_DISCHARGE
        return mode

    @property
    def _applied_image(self) -> tuple[int, float, float] | None:
        """StorCtl_Mod, InWRte and OutWRte of the last poll as the device applies them.

        Every reader of the polled rates goes through here: a rate StorCtl_Mod
        keeps off is ignored by the device, and the core mode, read on its own,
        named the direction of such a rate.
        """
        mode, in_rate, out_rate = (
            self._storage.stor_ctl_mod,
            self._storage.in_w_rte,
            self._storage.out_w_rte,
        )
        if mode is None or in_rate is None or out_rate is None:
            return None
        return mode, *_effective_rates(mode, in_rate, out_rate)

    @property
    def _rates(self) -> tuple[float, float] | None:
        """InWRte and OutWRte as the device applies them, or None before the first update."""
        image = self._applied_image
        return None if image is None else image[1:]

    @property
    def discharge_limit_pct(self) -> float | None:
        """The positive share of OutWRte, or None before the first update."""
        rates = self._rates
        return None if rates is None else max(rates[1], 0.0)

    @property
    def grid_charge_power_pct(self) -> float | None:
        """The negative share of OutWRte, as a positive percent, or None before the first update."""
        rates = self._rates
        return None if rates is None else _negative_share(rates[1])

    @property
    def charge_limit_pct(self) -> float | None:
        """The positive share of InWRte, or None before the first update."""
        rates = self._rates
        return None if rates is None else max(rates[0], 0.0)

    @property
    def grid_discharge_power_pct(self) -> float | None:
        """The negative share of InWRte, as a positive percent, or None before the first update."""
        rates = self._rates
        return None if rates is None else _negative_share(rates[0])

    @property
    def soc_minimum(self) -> int | None:
        """MinRsvPct rounded to a whole percent, or None before the first update."""
        value = self._storage.min_rsv_pct
        return None if value is None else int(round(value))

    async def set_mode(self, mode: ExtendedMode) -> None:
        """Write the mode/rate combination behind the extended mode, then own it."""
        async with self._write_lock:
            sunspec_mode, in_rate, out_rate = _MODE_TABLE[mode]
            # The device refuses a read for a moment right after a write (real
            # GEN24, fw 1.38.6-1: exception 4 on the block read that follows).
            # The coordinator's next poll picks the new values up instead.
            # The firmware refuses an invalid window on StorCtl_Mod 3 (exception
            # 3, issue 126), so that mode comes last: a rate it keeps off may
            # hold anything, and evcc leaves (1, 0, -50) or (2, -100, 0) there.
            # The higher rate goes first for a device already on 3: every mode
            # has one at full, which keeps the window valid whatever the other
            # still holds. Ordered by the target alone: the last poll may not
            # hold what the previous write left.
            rate_writes = sorted(
                [("in_w_rte", in_rate), ("out_w_rte", out_rate)],
                key=lambda write: -write[1],
            )
            kept = await self._grid_power_kept(mode)
            rate_writes = [write for write in rate_writes if write[0] != kept[0]]
            writes = [*rate_writes, ("stor_ctl_mod", sunspec_mode)]
            holding = await registers_holding(self._storage, dict(writes))
            # Encoded before the first write: the device refuses a read right after one.
            written = {
                name: await written_value(self._storage, name, value)
                for name, value in rate_writes
            }
            if kept[0] is not None:
                written[kept[0]] = kept[1]
            self._begin_a_write()
            for field_name, value in writes:
                if field_name not in holding:
                    await self._storage.write(field_name, value)
            self._extended_mode = mode
            self._unconfirmed_polls = 0
            self._written = written
            self._confirmable = True

    async def set_charge_limit_w(self, watts: float) -> None:
        """Write InWRte from watts, clamped to the charge rate maximum."""
        await self._write_rate(
            "in_w_rte",
            lambda: _watts_to_percent(max(watts, 0.0), self.max_charge_rate_w),
            allowed=lambda: self.extended_mode in CHARGE_LIMIT_MODES,
            refusal=ControlRefused(
                "charge_limit_not_in_mode",
                "Charge limit cannot be changed in the current storage mode",
            ),
        )

    async def set_discharge_limit_w(self, watts: float) -> None:
        """Write OutWRte from watts, clamped to the discharge rate maximum."""
        await self._write_rate(
            "out_w_rte",
            lambda: _watts_to_percent(max(watts, 0.0), self.max_discharge_rate_w),
            allowed=lambda: self.extended_mode in DISCHARGE_LIMIT_MODES,
            refusal=ControlRefused(
                "discharge_limit_not_in_mode",
                "Discharge limit cannot be changed in the current storage mode",
            ),
        )

    async def set_grid_charge_power_w(self, watts: float) -> None:
        """Write OutWRte as a negative rate: charging from the grid, not the PV."""
        await self._write_rate(
            "out_w_rte",
            lambda: -_watts_to_percent(max(watts, 0.0), self.max_charge_rate_w),
            allowed=lambda: self.extended_mode is ExtendedMode.CHARGE_FROM_GRID,
            refusal=ControlRefused(
                "grid_charge_power_not_in_mode",
                "Grid charge power can only be changed in Charge from Grid mode",
            ),
        )

    async def set_grid_discharge_power_w(self, watts: float) -> None:
        """Write InWRte as a negative rate: discharging to the grid, not covering load."""
        await self._write_rate(
            "in_w_rte",
            lambda: -_watts_to_percent(max(watts, 0.0), self.max_discharge_rate_w),
            allowed=lambda: self.extended_mode is ExtendedMode.DISCHARGE_TO_GRID,
            refusal=ControlRefused(
                "grid_discharge_power_not_in_mode",
                "Grid discharge power can only be changed in Discharge to Grid mode",
            ),
        )

    async def set_minimum_reserve(self, percent: int) -> None:
        """Write MinRsvPct as a whole percent between the SoC minimum bounds."""
        if not float(percent).is_integer():
            raise ControlRefused(
                "value_not_whole", "SoC Minimum must be a whole number"
            )
        if not SOC_MINIMUM_LOWEST <= percent <= SOC_MINIMUM_HIGHEST:
            raise ControlRefused(
                "value_out_of_range",
                f"SoC Minimum must be between {SOC_MINIMUM_LOWEST} and {SOC_MINIMUM_HIGHEST}",
                minimum=str(SOC_MINIMUM_LOWEST),
                maximum=str(SOC_MINIMUM_HIGHEST),
            )
        async with self._write_lock:
            await self._write_changed("min_rsv_pct", float(int(percent)))

    async def _write_rate(
        self,
        field_name: str,
        percent: Callable[[], float],
        *,
        allowed: Callable[[], bool],
        refusal: ControlRefused,
    ) -> None:
        # Decided under the lock: a mode switch queued ahead of this write
        # would otherwise be validated against the mode it is replacing, and
        # the rate maximum may change with it.
        async with self._write_lock:
            if not allowed():
                raise refusal
            admitted = self.extended_mode
            value = await written_value(self._storage, field_name, percent())
            mode, in_rate, out_rate = await self._image_for_a_rate()
            # A rate StorCtl_Mod keeps off is ignored by the device; another
            # controller's one-rate block mode leaves the user's limit there.
            switched_on = mode | (
                MODE_CHARGE if field_name == "in_w_rte" else MODE_DISCHARGE
            )
            if field_name == "in_w_rte":
                in_rate = value
            else:
                out_rate = value
            # With both at or below 0 the firmware refuses the write
            # (exception 3, issue 126), so say why instead.
            if in_rate <= 0 and out_rate <= 0:
                raise ControlRefused(
                    "limit_blocks_both_ways",
                    "A limit of 0 W would block charging and discharging at once, "
                    "which the inverter refuses",
                )
            # In the combined mode it also refuses a negative rate beyond the
            # other one (Fronius register map); another controller's image can
            # hold a grid mode there.
            if switched_on == MODE_CHARGE_AND_DISCHARGE and -in_rate > out_rate:
                raise ControlRefused(
                    "grid_power_beyond_window",
                    "The grid power exceeds the combined limit the inverter holds; "
                    "select the storage mode again",
                )
            holding = await registers_holding(self._storage, {field_name: value})
            self._begin_a_write()
            if field_name not in holding:
                await self._storage.write(field_name, value)
            if switched_on != mode:
                await self._storage.write("stor_ctl_mod", switched_on)
            # A poll that read the registers before this write judges the
            # image before it: until one confirms, that is no outside change.
            self._extended_mode = admitted
            self._written = {"in_w_rte": in_rate, "out_w_rte": out_rate}
            self._unconfirmed_polls = 0
            self._confirmable = True

    async def _grid_power_kept(
        self, mode: ExtendedMode
    ) -> tuple[str, float] | tuple[None, None]:
        """The grid power field selecting ``mode`` again leaves as set, and its value.

        Entering a grid mode starts its power at 0 W. The last poll may not
        hold a power written since, nor the one of a mode left since, and the
        mode last chosen may not be what the registers hold:
        another controller, a schedule or an ignored write leaves another
        image there.
        """
        field_name = _GRID_POWER_FIELDS.get(mode)
        if field_name is None or mode is not self._extended_mode:
            return None, None
        image = await self._live_image()
        # Unreadable for a moment right after a write: the power just set stays.
        if image is None:
            return field_name, self._written.get(field_name, 0.0)
        self._observe(image)
        if self._holds_selected(mode, *image):
            return field_name, image[1 if field_name == "in_w_rte" else 2]
        return None, None

    async def _image_for_a_rate(self) -> tuple[int, float, float]:
        """The image a rate write lands in: the live one, while it is the selected mode's.

        A limit mode leaves both sides to the user, so its table says nothing
        about them, and a schedule or another controller may
        have changed the mode since the last poll. Unreadable
        for a moment right after a write, the mode's table stands in; a mode
        kept across a restart wrote nothing, so only a live read confirms it.
        """
        image = await self._live_image()
        if image is None and self._holds_a_kept_mode:
            raise _kept_mode_unverified()
        if image is None:
            return _MODE_TABLE[self.extended_mode]
        selected = self.extended_mode
        self._observe(image)
        if not self._holds_selected(selected, *image):
            raise _mode_left()
        return image

    async def _live_image(self) -> tuple[int, float, float] | None:
        """StorCtl_Mod, InWRte and OutWRte as the registers hold them.

        None when one cannot be read. Read before the first write.
        """
        image = [await register_value(self._storage, name) for name in _IMAGE_FIELDS]
        if None in image:
            return None
        mode = int(image[0])
        return mode, *_effective_rates(mode, float(image[1]), float(image[2]))

    async def _write_changed(self, field_name: str, value: float) -> None:
        if not await registers_holding(self._storage, {field_name: value}):
            await self._storage.write(field_name, value)
