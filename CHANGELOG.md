# Changelog

## Unreleased

### Fixed
- `tools/inverter_dump.bat` now always redacts the address of the Wi-Fi access point (`bssid`), which inverters with firmware 1.43.7-1 report. Until now it did so only when the address was written with colons or hyphens.

## 1.5.0b2

Released 2026-12-22. On an older inverter with a Datamanager, the technician's login and setting the export limit now work; both are confirmed on one inverter, a Symo 8.2-3-M.

### Changed
- When a login fails with *Failed to connect*, the debug log now says why.
- When a Datamanager does not confirm a new export limit, the debug log now shows what it answered (issue 110).
- On a Datamanager with the technician role, the number `Export soft limit` is on by default: setting it is confirmed on one inverter, a Symo 8.2-3-M (issue 110). If you set up the entry with 1.5.0b1, the number stays off until you enable it.
- When you change `Export soft limit` on a Datamanager several times in quick succession, only the first and the last value are written.

### Fixed
- Setting the export limit on a Datamanager sometimes failed with *The Datamanager did not confirm the new export limit*, and the old value stayed (issue 110). The value is now sent together with the login, as other tools that write this page do; before, it went out without the login first.
- The technician's login on a Datamanager now also reads the login challenge from the header Fronius' web interfaces use for it. A Datamanager that sends it only there refused the login with *Failed to connect* (issue 110).

## 1.5.0b1

Released 2026-11-29. Older inverters with a Datamanager (SnapINverter, Symo Hybrid) are read with their smart meters, also several inverters on one Datamanager, and the technician role shows its export limit. None of this is confirmed on a device yet. A storage mode at 0 W stays after a restart while the inverter holds the same values.

### Added
- The smart meters of a Datamanager (SnapINverter, Symo Hybrid) are read, on Modbus units 240 to 244. This follows Fronius' manual and is not confirmed on a device yet (issue 110). `Load` is unknown while several inverters share the Datamanager, as one entry reads one of them, unless the meter is installed in the consumption path.
- On a Datamanager (SnapINverter): `State code`, the number the inverter's manual explains, and `Site power` and `Site energy` (today, this year, total) over every inverter on it. The site sensors are off by default unless several inverters share the Datamanager. This follows Fronius' manual and is not confirmed on a device yet (issue 110).
- Several inverters on one Datamanager: set up its address once for each of them. The setup asks for the inverter's number when there are several, or when the only one has another number than 1. The meters, `Load` and the site sensors belong to the entry that has them first; if you delete it, another entry takes them over at its next start, as new entities. This is not confirmed on a device yet (issue 110).
- On a Datamanager, the technician role shows the export limit: the soft and the hard limit with their states, the mode and the fail-safe mode. Enter the password of the Datamanager's `service` login. Only the entry that has the meters can use this role; set up the other inverters of the Datamanager without the web API. The values are read every 60 seconds at most. This follows one user's dump and is not confirmed on a device yet (issue 110).
- On a Datamanager with the technician role, the number `Export soft limit` sets the soft limit and switches it on. It is off by default: nobody has confirmed this write on a device yet. Check the value on the Datamanager's web page after the first change. Without a meter the limit applies to what the system generates (Fronius' manual).
- If a Datamanager uses the `float` SunSpec model type, the setup asks whether to switch it to `int+SF`, and does so only after you agree. Split-phase inverters are not offered the switch, as they are not read after it. This moves Modbus addresses for every device that reads the Datamanager. It follows Fronius' manual and is not confirmed on a device yet.

### Changed
- With the customer role chosen for a Datamanager (SnapINverter, Symo Hybrid), the setup recognizes it and asks to choose *Technician* or *Without the web API*. Until now it reported a failed login, whatever the password (issue 110).
- An entry without the web API on a Datamanager no longer requests pages the Datamanager does not have, and no longer creates event entities that stay empty. Event entities such an entry already has stay without a value, and you can delete them.
- `tools/inverter_dump.bat` also replaces the city of the time zone.
- On a Datamanager, `tools/inverter_dump.bat` also reads its own Modbus registers: the state code, the model type and the site totals.

### Fixed
- `Load` no longer shows the power of a sub-meter, a meter on one circuit such as a heat pump or a wallbox. Without a grid meter, `Load` uses the meter in the consumption path, also when a sub-meter has the lower address. This was wrong since callifo 0.3.0.
- A Symo Hybrid with a battery got no sensors at all. Its second input is now shown as the battery, charging or discharging as the battery's status says, and no longer counts as PV. This follows Fronius' manual and the registers a user published, and is not confirmed on a device yet.
- A storage mode with a limit of 0 W, such as *PV Charge Limit* at 0 W, showed as *Block Charging* or *Block Discharging* after a restart of Home Assistant or a reload of the entry, and its limit showed as unavailable. The mode now stays as long as the inverter still holds exactly the values it had before. If another program such as evcc changed them in the meantime, the inverter's values decide as before. The *Storage Control Mode* select keeps the mode, so it has to be enabled. If a restart already changed your mode, select it again after the update and set its limits again: *PV Charge Limit* and *Discharge Limit* start at the maximum, *PV Charge and Discharge Limit* with both limits at the maximum (issue 187).
- `Grid charge power` and `Grid discharge power` showed -0.0 W instead of 0 W in *Charge from Grid* or *Discharge to Grid* at 0 W. This was wrong since 1.4.0.
- `Load` showed -0.0 W instead of 0 W while the meter in the consumption path read 0 W. This was wrong since callifo 0.3.0.

## 1.4.2

Released 2026-11-25. It brings back the entities of an old entry after a failed delete, shows the address the Modbus IP restriction allows, and fixes errors in reading and writing. Coming from redpomodoro/fronius_modbus, read the README's *Coming from redpomodoro/fronius_modbus* first.

### Changed
- `tools/inverter_dump.bat` also reads Modbus unit 240 on a Datamanager (SnapINverter), where its meter usually answers (issue 110).
- If no meter answers on the usual Modbus units, `tools/inverter_dump.bat` looks at every unit by itself. This can take several minutes.
- Without the web login, before the battery's SoC mode was read from the web interface, or when the inverter reports no usable SoC mode, `Modbus storage reserve` is refused instead of being written to Modbus alone, because the battery's SoC window cannot be checked then. Log in again when Home Assistant asks for it, or try again once the web interface answers. Entries set up without the web API are not affected.
- On a Datamanager, `tools/inverter_dump.bat` reads only the export limit and battery settings of the settings behind the login. The other settings pages its interface names are listed in the file instead of being read. Its Modbus registers and Solar API are read as before.
- `Storage Control Mode` is unavailable while the inverter's storage registers cannot be read, instead of showing *Auto* or the last mode.
- With the Modbus IP restriction *allow this Home Assistant*, the setup now shows the address it will allow and lets you change it, also when it cannot find one itself. It asks when the inverter does not allow that address yet, or when you ask for it. Behind NAT, for example in a Docker container on a bridge network, the inverter sees another address, and allowing the wrong one blocked every Modbus control.
- If Modbus control stays blocked behind NAT because an earlier version allowed the wrong address, tick *Change the allowed address* in *Reconfigure* or *Configure* and enter the address of the computer Home Assistant runs on.

### Fixed
- The diagnostics download no longer contains the inverter's address while the Solar API firmware warning is shown, also for a warning an earlier version stored.
- A web setting written by an automation that was stopped mid-write could overwrite a newer value of the same setting.
- When the inverter refused the login just as an automation stopped the write, the web interface stayed off until a restart. Home Assistant now asks for a new login.
- A web setting waiting behind a newer value of the same setting was dropped when the newer one was stopped before its turn. It is now written.
- Updating straight from callifo 0.2.8 or older keeps the entity IDs and history of the grid meter's sensors and the reserve, and from 0.2.9 or older the temperature sensor once the web login is in place. They came back under new entity IDs before.
- An entry of redpomodoro 0.1.9, callifo 0.2 or 0.3 that is back without its entities after deleting it failed now gets them back with their history. An entry already set up with an earlier 1.x version stays as it is.
- A storage mode just set no longer falls back to another one when a few polls in a row could not read the storage.
- An inverter whose SunSpec map ends in a refused read no longer writes a warning to the log on every poll.
- A meter whose SunSpec map ends in a refused read is found, and a meter that refuses to answer is reported with its refusal instead of as silent.
- A meter that reports a wrong model length no longer stops the whole Modbus poll.
- The web login copes with a status page or a login challenge of another shape, and writing the export soft limit on an unexpected configuration gives a clear error.
- Texts: AFCI is spelled as Fronius does, combined control modes have a space after the comma, the event severity states are translated, `Charge from grid` shows a grid import icon, and the setup dialogs name every entity that goes without the web API.

## 1.4.1

Released 2026-11-18. A small update on 1.4.0: the reason shown while the setup waits for the inverter is in your language, and the integration names its category for the Marketplace catalog.

### Changed
- When the inverter does not answer at Home Assistant's start, the reason shown with *Failed setup, will retry* is now in your language.
- The integration names its category, Energy: Solar & batteries, so the Marketplace catalog can list it there.

## 1.4.0

Released 2026-11-16. The first stable release of the 1.x code here, which replaces 0.3.x. It contains every change from 1.0.0b1 to 1.4.0b3 below, and the change here on 1.4.0b3. Coming from 0.3.x, read the breaking changes under 1.0.0b1 below and the README's *Coming from 0.3.x* first.

### Fixed
- `Export soft limit` and `Target feed in` stopped at the inverter's rated power. Both count at the grid meter, where other inverters and generation add up, so a 6 kW inverter beside a balcony inverter could not get an 8 kW export limit (issue 154). The soft limit now goes up to the inverter's hard limit or protection limit while one of them is switched on, as the inverter requires; otherwise neither has a practical bound.

## 1.4.0b3

Released 2026-11-12. Storage modes set by another controller such as evcc show what the inverter does, a switch from redpomodoro 0.1.9 through the Marketplace keeps the entities, and the energy management outputs are new sensors.

### Added
- Switching from redpomodoro 0.1.9 through the Marketplace now keeps entity ids, names, areas and history: the first setup takes over what the deleted 0.1.9 entry left. Anything unclear, such as which of several meters 0.1.9 read, is left out. The devices usually start new, so set their names and areas again.
- `tools/inverter_dump.bat` can also read the settings of a Datamanager (SnapINverter) with its `admin` or `service` login (issue 110). It still only reads.
- Sensors for the inverter's four energy management outputs: `Energy management output 1` to `4` show whether a relay is on, and `Energy management output 1 reason` to `4 reason` why. They read the web interface without a login and are off by default.

### Changed
- A storage mode another controller such as evcc sets is logged at info instead of as a warning: with evcc it is normal operation, many times a day. The select's history keeps every change; a mode Home Assistant wrote that the inverter does not take stays a warning.

### Fixed
- If an inverter was still set up from redpomodoro 0.1.9, adding it again created a second entry with every entity twice. It now stops as already configured.
- Home Assistant 2026.11 logged `The deprecated constant CONN_CLASS_LOCAL_POLL was used from fronius_modbus` at every start, and Home Assistant 2027.5 removes that constant. The integration no longer uses it.
- With another controller such as evcc, the storage mode could show the wrong mode: StorCtl_Mod switches only one rate on in its charge and discharge modes, and the inverter ignores the other, but the integration judged both. evcc's hold after discharging showed *Discharge to Grid*, its hold charge after charging *Charge from Grid*; the limit and grid power numbers showed the ignored register, and the `Core storage control mode` sensor could name the direction of a rate the inverter ignores. They now follow only the rates the inverter applies.
- In those one-rate block modes, a charge or discharge limit set in Home Assistant went into the rate the inverter ignores and had no effect; setting it now also switches that rate on. A 0 W limit beside a rate that is off is no longer refused as blocking both ways.
- Block Charging, Block Discharging and Charge and Discharge Limit failed with Modbus exception 3 after another controller such as evcc had left a rate the inverter ignores below 0, for example hold after forced discharge (issue 126). The rates are now written before the mode.
- Updating from redpomodoro 0.1.9 gave the entities and the device of its meter to the primary meter, even when 0.1.9 had been set up to read another one: on a site with two meters their history continued under the wrong meter. They now follow the meter 0.1.9 read; while that meter is not found, they stay as they are.
- Setting `Export soft limit` failed with *400 Bad Request* (`softLimit_disabled`) while export limitation was switched off on the inverter, *Power Control* on its Export Limitation page (issue 154). The number is now unavailable while Power Control is off, and a write in that moment is refused with a message that says so.
- A storage mode another controller left by setting only a rate to 0 kept showing (issue 141): for example evcc's hold charge after a PV charge limit set in Home Assistant still showed the PV charge limit until a restart. Such an image is shared by two modes; it now counts as the selected mode only while it holds what Home Assistant wrote, so Home Assistant's own 0 W keeps its mode and another controller's switches it. A limit set in Home Assistant in that moment, before the next update, is refused instead of overwriting the other controller's setting.

## 1.4.0b2

Released 2026-11-05. The first release with the 1.x code, which replaces 0.3.x. `Load` keeps its sign, and updates from redpomodoro 0.1.9 and from 0.3.3 and later keep their entities. Coming from 0.3.x, read the breaking changes under 1.0.0b1 below and the README's *Coming from 0.3.x* first.

### Moved
- Development continues in [callifo/fronius_modbus](https://github.com/callifo/fronius_modbus): the 1.x code from the Varitras/fronius_modbus fork replaces 0.3.x there, with the history of both. The domain stays the same, so entries, entities and history are kept.

### Added
- A brand icon, shown on the integration's pages in Home Assistant.
- `tools/inverter_dump.bat` reads every Modbus unit with `-AllUnits`, to find a meter outside the usual numbering.

### Changed
- **`Load` can be negative.** With other generation behind the grid meter that the inverter does not see, such as a balcony inverter or an AC-coupled battery, it is the household's consumption minus that generation, and negative while that generation exports; it used to stop at 0 W. Automations, templates and energy calculations that expect 0 W or more need a look.
- `Load` no longer repeats the previous reading when the inverter reports about 0 W while the house exports, and is no longer unknown when a negative sum comes with battery charging: with other generation behind the meter, both are real readings.

### Fixed
- Updating from redpomodoro 0.1.9 kept only the MPPT sensors: the other entities stayed behind unavailable beside new ones, some with a `_2` suffix, each device showed up twice, and the first start with a web login deleted the old entities. They now continue under their entity ids with their history, and the devices keep their area, name and automations. `Storage power` has no successor. The temperature follows once the web login is in place. Going through 0.3.x first still loses most of them; that step cannot be undone.
- A load step between the inverter read and the meter read showed in `Load` as a spike, because the other inverter models were read in between. The meter is now read right after the inverter, and `Load` is unknown for an update in which the two reads lie more than half a second apart.
- Updating from callifo 0.3.3 or later replaced the `AC Module Temperature`, `DC Module Temperature` and `Battery Module Temperature` sensors with new ones under new entity ids; their history stayed behind. They now continue as `AC module 1 temperature`, `DC module temperature (3)` and `DC or battery module temperature` with their entity ids, also when the update comes while the inverter does not report the module.
- Updating from the callifo 0.3.4-rc2 pre-release replaced several sensors and the `Inverter connection` select with new ones under new entity ids, because that version wrote their unique ids in lowercase: the AC currents, voltages and per-phase power of the inverter and the meters, the inverter's control status sensors and the storage ratings. They now continue under their entity ids; where 0.3.4-rc2 had left the earlier entity beside its own, the earlier one is kept with its history.

## 1.4.0b1

Released 2026-10-31. A beta on 1.3.0: an optional fast read of the grid meter's power for battery controls that follow feed-in and draw, the export soft limit on inverter firmware 1.42, and safer handling of unusual meter and MPPT answers. No new entry migration; unique ids and entity ids do not change.

### Added
- An optional interval for the grid meter's power, from 1 to 60 seconds and shorter than the update interval: the primary meter's *Power* sensor is then read on its own, so a battery control that follows feed-in and draw sees a change within that time. Everything else stays on the update interval. Off by default; set it under *Configure*.

### Fixed
- An invalid reported meter address could stop entry setup. Only Modbus units 1-247 are now kept; leaving out a unit makes the meter list unconfirmed, so no entity is removed because of it.
- A smart meter the inverter's web interface listed without a usable address was left out as if it were gone, so a reload could remove the entities of a meter that still exists. Such an answer now leaves the meter list unconfirmed.
- An MPPT model whose module count disagrees with its length, or reports none, read the following model as a module or dropped all modules, which could move the battery's charge and discharge paths. The module layout now follows the model length; a disagreeing count marks the MPPT read as failed until it fits again.
- On inverter firmware 1.42, `Export soft limit` read unknown and setting it failed with *400 Bad Request* (issue 154): that firmware keeps the limit's watts in another place of its export limit settings. Both are now read and written where the firmware keeps them; older firmware is unchanged.
- A setting the inverter's web interface rejected with an error status, such as `Export soft limit` answered with *400 Bad Request* (issue 154), failed with the status alone. The error now names the fields the inverter reports as refused.

## 1.3.0

Released 2026-10-22. First stable release of 1.3. It contains everything from 1.3.0b1 below, and the changes here on 1.3.0b1. No new entry migration; unique ids and entity ids do not change. The documentation moved to the wiki.

### Changed
- The full documentation moved to the [wiki](https://github.com/Varitras/fronius_modbus/wiki): every entity with its English and German name, source and range, the battery and inverter controls, the inverter's events, how data updates, examples, troubleshooting and migration. The README keeps the overview, installation, setup and removal.

### Fixed
- After a firmware update the device page kept the old firmware version, and a Solar API repair the update had settled stayed open, until Home Assistant restarted. Once the inverter answers again after an outage, the integration reads the version of the inverter and its meters again and reloads the entry if it changed.
- The Modbus IP restriction choice that allows this Home Assistant now says what it does while the inverter's restriction is off: Home Assistant becomes the only allowed host, so another device that controls the inverter over Modbus must be added in the inverter's web interface. The README says so too, and corrects the grid status rule, the storage diagnostic sensors, the rounding of the Modbus storage reserve, the diagnostics while the inverter is offline, and the order of the negative-price example (the rate before the AC limit is enabled).

## 1.3.0b1

A beta on 1.2.0 with a broad round of fixes. Storage writes now judge the inverter's live registers and refuse, with a reason, what the firmware would refuse; updates from callifo keep entities, names, titles and the chosen role; enabling Modbus TCP keeps an RS485 client served; the README lists every entity. No new entry migration; unique ids and entity ids do not change.

### Added
- A device the inverter no longer reports, such as a removed meter or battery, can be deleted on its device page. The integration still deletes none on its own: one short answer must not take a device with its history.

### Changed
- The inverter's active controls sensor (`StActCtl`: power reduction, constant reactive power, constant power factor) is `Control mode` ("Steuermodus"), not `Core storage control mode`, the name of the storage sensor beside it. Its entity id does not change.

### Fixed
- Enabling Modbus TCP on an inverter whose Modbus server served RTU alone switched it to TCP alone and cut off the device reading it over RS485. It now becomes `TCP & RTU`.
- A second storage mode change before the next poll could pass through a rate window the inverter refuses (both rates at or below zero), for example Charge from Grid followed quickly by Block Charging; the inverter stayed in the old mode. The rates are now ordered by the target, not by the last poll (issue 126).
- A burst of values for one web number (such as `Backup reserve` stepped from 10 to 50, or an automation setting several values) reached the inverter as every single value, each stalling its Modbus side, instead of the first and the last as 1.2.0 promised: Home Assistant ran the numbers one at a time and the burst never piled up.
- A new password entered in Configure with every other setting unchanged was stored, but the running entry kept the old token: nothing reloaded it, and the next refused poll could delete the new token and ask again. A host fixed in Configure on an entry that had not loaded did not take effect either. Configure now reloads the entry whenever no update listener does.
- Updating from callifo 0.3.0 or older migrated only one of two entities that shared a unique id there (the sensor and the control of `Conn`, `ac_limit_enable`, `ac_limit_rate`, `soc_minimum`, `export_soft_limit`). The other was deleted and came back under a new entity id, so automations using it stopped working. Both now keep their entity ids.
- On an inverter whose SunSpec map ends in a refused read (redpomodoro issue 105), a link that stopped answering was never recognised as down: every poll waited out a timeout per sub-system, the stale connection was never replaced, the bridge after a web write did not hold, and the outage was logged as an error instead of once at info.
- The export soft limit stopped at 15 kW and `Target feed in` at ±20 kW, whatever the inverter: a Verto or a Tauro could not set a realistic export limit. Both now span the inverter's rated power (`WMax`), as `AC limit rate` already did.
- A restart while an MPPT string was dark (at night it reports no current, voltage or power) deleted that string's sensors, with the names and entity ids the owner had given them, until a later reload created them anew. A sensor once registered now stays and reads unknown.
- `tools/inverter_dump.bat` learned harmless words from a field description (`_psk_meta`: "String", "Password") and from a sensitive object's settings (an address mode "manual"), then cut them out of every answer, keys included: channel names broke apart and option lists lost entries. It now learns only the values right under a sensitive key; everything beneath one is still replaced.
- `tools/inverter_dump.bat` left a Datamanager's serial number (`UniqueIdentifier` in `GetLoggerInfo`) in the file; it is redacted now.
- Configure, Reconfigure and a new login put the generated title back over a title the owner had given the entry. Only a generated title now follows the settings, as it already did when the inverter moved to a new address.
- A second setup of an inverter whose setup was still open aborted with the raw key `already_in_progress`; it now has a text.
- An enum sensor whose device value no option names failed its state write on every poll; it reads unknown now. The inverter's active controls (`StActCtl`) sent such a value for a control beyond the first three.
- The inverter's address still reached the log and the diagnostics: through the pollers' names, which were the entry title, through the Modbus library's connection error, and through the error of a control that could not be switched back on. The integration's own log lines and the diagnostics now name no host, as 1.0.0b3 promised. Home Assistant's own setup messages still name the entry by its title, which holds the address unless the owner renamed it.
- The web login's hash (md5 or sha256), learned once per inverter, outlived a device that changed it, for example a replaced unit at the same address: every login failed until Home Assistant restarted. A refused login now asks the device again.
- A battery setting written while its entry was reloaded or removed started a web refresh of the unloaded entry ten seconds later.
- A web login lost in the middle of a poll threw away what that poll had already read without a login: the component sensors and the active events were unknown until the next poll.
- A language file of the event texts that failed to load once kept the events in English, or as bare short names, until the entry was reloaded. A file that failed is now read again at the next poll.
- Selecting `Charge from Grid` or `Discharge to Grid` again before the next poll set the grid power back to what that poll had read, so an automation that re-asserts its mode undid the power it had just set; entering one of them could also bring back the power of an earlier visit. Entering a grid mode now starts at 0 W, as documented, and selecting it again keeps the power set in it, as long as the inverter still holds the mode; otherwise the power starts at 0 W again.
- Updating from callifo 0.2.8 to 0.3.0, or from 0.1.9, while an MPPT string was dark deleted that string's sensors with the names the owner had given them. They are now migrated like the others.
- Updating from callifo 0.3.0 or older replaced a title the owner had given the entry with the generated one.
- A limit of 0 W while the other direction was already at 0 W blocks both directions, which the inverter refuses; the owner got a bare Modbus error. This is a charge limit of 0 W in `Block Discharging`, a discharge limit of 0 W in `Block Charging`, or the second of two 0 W limits in `PV Charge and Discharge Limit`; a value just above 0 W that the register stores as 0 counts the same. Such a value is now refused with a reason.
- A limit or grid power set after a schedule or another controller had changed the storage mode, before the next poll, went into the image of that other mode; for a grid power the inverter refuses it. It is now refused with a reason: select the mode again. The same holds for a grid power beyond a combined charge and discharge limit another controller left in place.
- Updating from callifo 0.3.2 or 0.3.3 turned an entry whose owner had chosen the `customer` role into `technician` when a technician token was still stored for the host, and deleted the customer token. The chosen role now stays.
- Selecting `Charge from Grid` while the entry waited for a new web login set the mode but left grid charging as the inverter had it, without a word. It is now reported as an error, as a refused permission already was.
- An entry set up while the MPPT strings were dark, for example at night, got their current, voltage and power sensors only at the next restart. It now reloads once a string sends a value.

## 1.2.0

First stable release of 1.2. It contains everything from the six 1.2.0 pre-releases below, and the changes here on 1.2.0b6. Entries from 1.1.x migrate on their own to minor version 14; unique ids and entity ids do not change. Automations that wait for the throttle states `export_limit` or `active_power_control` need the new states: neither is reported any more (see 1.2.0b5).

### Changed
- `Active event`, `Active events` and `Inverter event` show the events the web interface shows a customer login, whatever login the entry uses: an event of the technician or service level could stay active for weeks there without the owner finding it anywhere.
- The Modbus sensor `Events` is `Event severity` ("Ereignisstufe"), so it no longer reads like the active events next to it. Its entity id does not change.

### Added
- `Active service event`, `Active service events` and `Service event`, disabled by default: the technician and service level events, and those of a level in no known form, which the web interface hides from a customer login.

## 1.2.0b6

A beta on 1.2.0b5 that brings the inverter's own events into Home Assistant, reads the extra modules, fans and temperatures a larger inverter reports, names the module sensors as the inverter's web interface does, and asks before the setup switches the inverter's SunSpec model type. No migration; unique ids and entity ids do not change.

### Added
- Sensors for the modules, fans and second ambient temperature a larger inverter reports: a Verto 30.0 Plus reports module temperatures 1–5 and 9, fans 1, 2, 3 and 5 and a second temperature. Module temperatures 1–10, fans 3–5 and the second temperature exist only where the inverter reports them.
- `Surplus power available` ("Überschuss verfügbar"), disabled by default: an undocumented flag of the component endpoint, seen set while an export limit curtailed PV and clear otherwise, also while the AC limit held the output.
- The inverter's events, from its own web interface and without a login: `Active event` shows the leading active event's text in Home Assistant's language with its code, severity, level and time as attributes; `Active events` counts them; the event entity `Inverter event` fires once for every new entry of the inverter's log, also for entries that last no time at all. Modbus reports events only as severity bits and none of the service level.
- `tools/inverter_dump.bat`: saves everything the inverter's web interface and its SunSpec registers read out into one JSON file, with serial numbers, addresses and names redacted by default, to debug a setup or add a device.

### Changed
- Module and temperature sensors carry the names the inverter's own web interface uses: `AC module 1–6 temperature` ("Temperatur AC-Modul 1–6"), `DC module temperature (3/9/10)` ("Temperatur DC-Modul"), `DC or battery module temperature` ("Temperatur DC- oder Batteriemodul"), `Internal temperature` ("Innentemperatur") and `Ambient temperature 2` ("Umgebungstemperatur 2"), instead of numbered power modules. Entity ids do not change.
- The battery's `Current power limit` is `Current charge limit` ("Aktuelle Ladegrenze"): it fell to 0 W near a full battery while the discharge limit stayed, so it is the charge counterpart of `Current discharge limit`.

### Fixed
- The setup switched the inverter's SunSpec model type from `float` to `int + SF` without asking; an external device reading the float models may no longer work after that. It now asks first while the inverter's Modbus is on; declining leaves the inverter as it is.
- Two entries set up at the same time on a fresh installation kept only one Web API token; the other asked for its password again after a reload.
- While the MPPT block did not answer, a negative household load during battery charging showed as 0 W; it is unknown now.

## 1.2.0b5

A beta on 1.2.0b4 that makes the throttle reason report a limit that actually holds the output, renames several sensors after what they measure, and makes discovery confirm a moved inverter before following it. No migration; unique ids and entity ids do not change. Automations that wait for the throttle states `export_limit` or `active_power_control` need the new states (see below).

### Throttle reason

The sensor used the Modbus signals, which only say a limit is switched on: an AC limit left at 100 % read as throttling, and an export limit holding the output read as "not throttled". It now follows the inverter's component endpoint, which reports whether a limit holds the output, and it follows the web poll too.

| Raw state | 1.2.0b4 (EN) | 1.2.0b4 (DE) | 1.2.0b5 (EN) | 1.2.0b5 (DE) | Reported when … |
|---|---|---|---|---|---|
| `none` | Not throttled | Keine Drosselung | Not throttled | Keine Drosselung | no limit holds the output |
| `inverter_state` | Inverter reports throttling | Wechselrichter meldet Drosselung | Inverter reports throttling | Wechselrichter meldet Drosselung | the inverter reports throttled itself (a GEN24 did not) |
| `ac_limit` | – | – | **AC limit** | **AC-Leistungsbegrenzung** | a percentage limit is reached, e.g. the AC limit |
| `feed_in_limit` | – | – | **Export limit** | **Einspeisebegrenzung** | a limit in watts is reached, measured with the export limit |
| `several` | Several reasons | Mehrere Gründe | Several reasons | Mehrere Gründe | more than one reason at once |
| `export_limit` | Export limit | Einspeisebegrenzung | AC limit | AC-Leistungsbegrenzung | **never** – kept for older history only |
| `active_power_control` | Active power control | Wirkleistungsvorgabe | Active power control | Wirkleistungsvorgabe | **never** – kept for older history only |
| unknown | – | – | – | – | no reason found while a source is missing |

In 1.2.0b4, `export_limit` was labelled "Export limit" / "Einspeisebegrenzung" although it meant the AC limit. Older history entries with `export_limit` now carry the correct label "AC limit".

### Renamed sensors

| Sensor | 1.2.0b4 (EN) | 1.2.0b5 (EN) | 1.2.0b4 (DE) | 1.2.0b5 (DE) |
|---|---|---|---|---|
| Production limit | Production limit | **Output power limit** | Aktuelle Produktionsgrenze | **Zulässige Ausgangsleistung** |
| Production limit reached | Production limit reached | **Output limited** | Leistungsgrenze erreicht | **Ausgangsleistung begrenzt** |
| Max charging power | Max charging power | **Charge/discharge reference power** | Lade-Referenzwert | **Lade-/Entlade-Referenzleistung** |
| AC power | AC power | – | AC-Leistung | **AC-Wirkleistung** |
| Power / L1–L3 (smart meter) | Power | – | Leistung | **Wirkleistung** |
| Exported / Imported, total and L1–L3 (smart meter) | Exported / Imported | – | Exportiert / Importiert | **Eingespeist / Bezogen** |
| State of health | State of health | – | Gesundheit (SoH) | **Gesundheitszustand (SoH)** |
| Battery max charge / discharge power (DC-DC) | unchanged | – | Batterie max. Lade-/Entladeleistung | **Speicher max. Lade-/Entladeleistung** |
| Feed-in point frequency / voltage | unchanged | – | Einspeisepunkt Frequenz / Spannung | **Frequenz / Spannung Einspeisepunkt** |
| AC limit enable (select) | AC limit enable | – | AC-Begrenzung aktivieren | **AC-Leistungsbegrenzung aktivieren** |

Only the displayed names change; entity ids, history and automations stay. A name you gave an entity yourself stays too.

### Security
- Discovery follows an announced new address only when a Modbus read finds the inverter's serial number there and no longer at the entry's address; an announced address that does not answer yet is read again for a few minutes. The serial number an announcement carries is no secret, so anyone able to send mDNS could turn an entry, and its Web API login, to another host.

### Changed
- `Throttle control` is disabled by default for new entries: it reads the same flag as `AC limit enabled`. Entries that have it keep it.
- A counter reading the total guard ignores and a Modbus outage the integration bridges after a web write are logged at debug level, not as warnings. A counter jump the guard adopts is still a warning.
- The price automation example in the README compares the price on every change, at start, and after a reload of the automations or the integration.

### Fixed
- The sensors from the inverter's component endpoints show as many digits as their unit is worth (fans and power without decimals, temperatures and voltages with one, frequency with two) instead of the raw float32 value. Only the display changes; the stored state keeps its value.

## 1.2.0b4

A small update on 1.2.0b3: it removes a deprecation warning Home Assistant logged for the discovery, adds the smart meter's per-phase energy for meters that count it, and counts the Tauro among the known models. No migration; existing entities, unique ids and entity ids do not change.

### Added
- The Tauro and Tauro ECO count as known models: Fronius publishes the GEN24's SunSpec register maps for them. Setting one up no longer logs an untested model.
- The README describes use cases, gives automation examples, and says what an entry without the web API and an older Datamanager inverter need.
- Per-phase import and export energy of the smart meter, for a meter that counts them per phase (some report 0, SunSpec's "not implemented"). The six sensors come disabled.

### Fixed
- Discovery no longer uses `device_registry.async_get_device`, which Home Assistant 2026.9 deprecated and logged a warning for; it would stop working in 2027.8. A test now fails on any deprecated call Home Assistant reports for the integration.

## 1.2.0b3

Three additions on 1.2.0b2: the web API becomes optional, the inverter is discovered over
mDNS and follows a new address, and a missing login is asked for through Home Assistant's
own reauthentication. A pre-release because entries migrate to minor version 14 and the
login handling changes; existing entities, unique ids and entity ids do not change.

Running an entry without the web API needs Modbus TCP switched on in the inverter first.
If discovery or the new login behaves unexpectedly on your setup, please open an issue.

### Added
- Discovery over mDNS: Home Assistant offers the inverter under Discovered and fills in its host. An inverter already set up is recognized by its serial number, and an entry set up with an IPv4 address follows the inverter to a new address, its Web API token included.
- The web API is optional: choose *Without the web API* as the access role to set an entry up on Modbus alone, without a password or a stored token. The Modbus sensors and controls, the component sensors and the list of smart meters stay, since those endpoints answer without a login; the settings that live only in the inverter's web configuration are not there. Switching an existing entry to it deletes its token and removes the web entities. The new login Home Assistant asks for offers the same choice.

### Changed
- A missing or rejected Web API login is asked for through Home Assistant's own reauthentication on the integration, not a Repairs item. It asks for the role and its password, or offers to go on without the web API; an open Repairs item from an earlier version goes at the next start, or, on an entry that is disabled, when it is confirmed.
- `Production limit`, `Production limit reached`, `Battery max charge power (DC-DC)` and `Battery max discharge power (DC-DC)` are created only once the inverter reports them, like the power modules. Older firmware lacks these fields and showed four sensors that stayed unknown. Existing entries keep the ones they have; entries migrate to minor version 14.
- The component sensors are read without a login. They keep reading after the web login is lost while Home Assistant runs; the settings it guards go unavailable as before. A login the inverter refused is not sent again.

### Fixed
- The export soft limit shows only for a switch the inverter reports as on. A value like "off" read as an active limit.
- An export limit block or a battery value of an unexpected shape, such as an infinite number, leaves that value unknown instead of failing the whole web poll. An export limit that is no number shows as unknown; the power sensor could not take it.
- A new login whose entry is removed while it runs keeps no token; the repair it replaces reported success and left the new token behind.

## 1.2.0b2

Fixes on 1.2.0b1, a write policy, and new sensors. The integration writes only what
differs from what the inverter holds and keeps the inverter settings it does not own, and it
shows what the inverter's component endpoints add beyond Modbus. A pre-release because the
Modbus restriction checkbox becomes a choice and entries migrate to a new minor version;
existing entities, unique ids and entity ids do not change.

Battery settings over the web API are now sent one field at a time, checked on a GEN24. If
changing a SoC limit, the target feed-in or a charge source is refused on your inverter,
please open an issue.

### Added
- Sensors from the inverter's component endpoints, which the web API poll already reads: power module temperatures, fans, per-phase AC power, the production limit and whether it is reached, the battery converter's charge and discharge limits, grid validity, and the power stage firmware on the inverter; the battery's state of health. Feed-in point voltages and frequency, the DC link voltage, the operating time, the time in backup mode, cell and BMS temperatures, the battery's current limits and its nameplate values come disabled. The battery's firmware and hardware version appear on its device page. No sensor takes their serial numbers or device ids; the battery's serial number stays on its device page, as before.

### Security
- Setup and reconfigure no longer lift a Modbus IP restriction set on the inverter. With the restriction checkbox unchecked, which is the default, the integration wrote the restriction off and opened a restricted Modbus server to every host on the network. The checkbox is now a choice between keeping the inverter's setting (the default), restricting Modbus to Home Assistant, and lifting the restriction. Existing entries migrate from checked to "restrict to Home Assistant" and from unchecked to "keep", never to "lift".
- The stored web token is written readable by Home Assistant only. The Digest token alone authenticates to the inverter, and Home Assistant's default storage wrote it world-readable; an existing token file is rewritten on the next start.
- A stored web token is deleted once no entry uses its host and role: on removing the entry, on moving an entry to another host or role, and when the migration to a single role keeps the other one. It had outlived all three. A token minted during setup is kept only once the inverter answered and the entry was created; a failed or aborted setup left it behind.
- A setup, reconfigure, options change or repair for a host another entry already owns is refused before the inverter is contacted. It wrote the Modbus settings, including the IP restriction, and only then reported the host as taken.
- An aborted setup leaves the stored token of the entry that already serves the host alone, and a settings change that fails late keeps the token its entry now logs in with. A stale token came back in both cases.

### Fixed
- Enabling Modbus TCP keeps the rest of the inverter's Modbus settings. The integration wrote a fixed block that moved both RS485 ports to master and switched the `TCP & RTU` mode to TCP alone, cutting off a device that reads the inverter over RS485; it now writes back what it read and changes only its own fields. Restricting Modbus to Home Assistant adds its address to the hosts already allowed instead of replacing them.
- Switching the Solar API on keeps the inverter's own switch that enables it for discovered devices; it was cleared on every change. Switching the Solar API off still clears it, or a discovered device would switch the API back on.
- A web login lost at setup no longer deletes the web entities, and with them the entity ids an owner chose. A rejected token read as an entry without the web API, and the stale-entity cleanup retired everything the web API provides; after a restart without the token it took the second meter's entities too. A missing login now blocks the cleanup like a failed poll.
- A rejected technician token is the one deleted when the meter topology read fails; the customer token was deleted in its place, and the rejected one was offered again on every start.
- An HTTP error from the export-limit endpoint fails the web refresh instead of reading as "no export limit". Only a 404, from firmware without the endpoint, still means the limit is not there.
- The inverter and battery component reads (inverter temperature, cell temperature, battery manufacturer, model and serial) no longer hide a failing endpoint. Their values still turn unknown instead of taking the controls down, but an error other than a 404 is logged once as a warning, and again at info when the endpoint answers. A switched-off inverter is left to the refresh, which already reports it.
- Selecting Charge from Grid reports an error when the web interface refuses the grid charging flags. The storage mode was set and the control showed success, while the battery could not charge from the grid; the message now says so.
- An energy total accepts a new counter range only from samples that agree with each other. A spike between two low readings (10, 100000, 10) counted as three confirmations and put a false reset into the long-term statistics.
- A meter whose register map moved is read at its new address even when the first rediscovery was aborted. The new address was remembered before the rediscovery finished, so the retry kept the component bound to the old registers.
- Diagnostics download while the inverter is offline, with the last poll and its report; the raw registers show which error kept them from being read. The download failed as a whole.
- Reconfigure and Repairs reload the entry once; they reloaded it twice.
- A web control used while the inverter's web interface does not answer shows a translated error. It surfaced as an unknown error with a traceback in the log since 1.1.1.
- An AC limit or power factor override that was on stays on when its new value cannot be written; a scale factor the value could not be converted with left the control switched off.
- The Modbus storage reserve in manual SoC mode checks the SoC window the inverter holds before it writes Modbus, and is refused when that window cannot be read. When the web interface refuses the reserve after Modbus took it, the error says so, since the two minimums then differ.
- One HTTP 404 from a component endpoint that answered before keeps its registered sensors, as unknown; the next start deleted them.
- A failed battery component read keeps the battery's manufacturer, model and serial instead of replacing them with a generic name.
- A Modbus configuration answer of the wrong shape no longer fails the whole web refresh, and its RS485 part is checked before it is written back.

### Changed
- A control set to the value the inverter already holds writes nothing. Every write used to reach the inverter: a Modbus register, and for the AC limit and the power factor a second-long switch-off of the enable flag around it; a battery setting over the web API, and with it the Modbus recovery window and a delayed refresh. The comparison is made against a fresh read, not the last poll, so a value another controller changed in between is still written; when that read fails, the value is written as before, except a SoC limit, which is refused without the window it has to fit.
- A web write sends only the field asked for, and only when it differs; a field the inverter names as refused in its answer is reported as an error. Changing one SoC limit, one charge source, the target feed-in or the self-consumption mode no longer re-sends the other values from the last poll, which undid a change made in the inverter's web interface or by another controller in between. The SoC window is checked against a fresh read.
- The inverter temperature and the battery cell temperature are read like the new component sensors. Firmware without the component endpoints (HTTP 404) gets no such entity, instead of one that stays unknown.

## 1.2.0b1

A quality-scale round: translated error messages, icons in `icons.json`, declared parallel
updates, and outage logging per sub-system. A pre-release because the error texts a user sees
change; entities, unique ids and entity ids do not.

### Fixed
- The Solar API repair explains the firmware risk again. Since 1.0.0b1 its steps showed the text of the reconfigure form, and the repair raised after a rejected login told the owner nothing about why it was there.

### Changed
- Entity icons moved from the code into `icons.json`, the way Home Assistant resolves them now. The icons themselves are unchanged.
- Errors from a refused or failed write reach the user in their language. The library raises keyed errors, and the entities hand the key to Home Assistant; messages no longer name the control, which the user just touched anyway.
- Every platform declares how many actions Home Assistant may run at once: one for the controls, none for the sensors.
- A meter or other sub-system that stops answering is logged once at info, and once more when it answers again, the way the quality scale asks for an unavailable device. A sub-system that answers with a refusal is still a warning.

## 1.1.2

First field feedback on 1.1.x and a second controller on the same inverter. Three fixes, and
write bursts are coalesced instead of hidden behind sliders.

### Fixed
- A web write shows its value at once. The select for self-consumption optimisation snapped back to the old option and only caught up with the delayed refresh ten seconds later; every web write now hands the entities its result immediately.
- The storage `Capacity` sensor keeps its long-term statistics. 1.0.0b1 dropped its state class because Home Assistant does not allow `measurement` on the energy device class, which handed every upgrading installation a statistics repair; the rating is stored energy, and that device class allows it.
- A storage mode another controller wrote on a different base mode, the way evcc holds with `StorCtl_Mod` 2 where this integration writes 3, is adopted once instead of being logged as an outside change on every poll.

### Changed
- The web percent limits are input boxes again. The sliders of 1.1.0 were a stop-gap against write bursts, which the rule below now handles.
- A burst of values for one web control reaches the inverter as its first and its last value. Calls queued behind a running write return once a newer value has taken their place, so an automation stepping a limit ten times no longer stalls the inverter's Modbus side ten times. The last caller still receives the last write's error.

## 1.1.1

Fixes on 1.1.0: log hygiene on the web side, two sentinel and retry edge cases, and
reproducible CI pins. No entity changes.

### Fixed
- Web API transport errors no longer carry the device address into the log, on the poll and on the login. Every call into requests goes through one function that translates its errors, and a guard keeps it that way, so a bug report's log names the error type, not the host.
- An HTTP error answer from the inverter's web server is logged as an error again. It had been classed with the switched-off device, because requests derives its HTTP errors from `OSError`.
- The throttle reason stays unknown while the limit enable flag or the limit percent is unimplemented on the device, instead of reporting `export_limit` or `none` from a sentinel.
- A meter that comes back after being undecided keeps its first failed read to itself. It used to fail the whole Modbus poll, taking every Modbus entity with it for that refresh.
- The HACS and hassfest actions are pinned to a revision, like the other workflow actions.

## 1.1.0

The battery web controls follow the inverter's own two switches. Display names change, unique ids
and entity ids do not; automations keep working, only the names in the UI differ.

### Changed
- The web SoC window follows the inverter's own switch. `SoC Maximum` and the new `SoC Minimum (Web API)` are writable while `BAT_M0_SOC_MODE` is manual, whatever the energy management mode; switching `HYB_EM_MODE` no longer rewrites the SoC window or forces its mode. Before, both hung on the wrong switch, and a minimum set in the inverter's UI never reached Home Assistant.
- The web SoC limits and the backup reserve are sliders. Each step of the input box was a web write, and a burst of them stalls the inverter's Modbus side long enough for other integrations on the same connection to time out.
- Renamed for what they do: `Battery API mode` is now `Self-consumption optimisation`, and the Modbus `SoC Minimum` (model 124 `MinRsvPct`, only applied under Modbus storage control) is now `Modbus storage reserve`. Unique ids are unchanged.

### Added
- A `SoC Minimum (Web API)` number shows and sets `BAT_M0_SOC_MIN`, the minimum the inverter's own UI shows.
- A `Backup reserve` number sets the battery share kept for backup power (`HYB_BACKUP_RESERVED`), in either battery mode.
- A `Web API SoC mode` select shows and switches the inverter's `BAT_M0_SOC_MODE`, the switch that decides whether the SoC window is writable. The README had claimed it was shown already.

## 1.0.0

First stable release of the rewrite. It contains everything from the three 1.0.0 pre-releases
below; upgrading from 0.3.x follows the migration notes under 1.0.0b1.

### Added
- A `Throttle reason` sensor says whether the inverter is limiting its output and why: the operating state it reports itself, an active power setpoint, or an export limit that is switched on below full power. It stays unknown while one of those sources could not be read, rather than claiming there is no throttling.

## 1.0.0b3

A broad round of fixes, plus the single-role Web API login. Entries migrate on
their own; an entry that had a technician token keeps technician access.

### Changed
- The Web API uses one role per entry: pick `customer` or `technician` during setup and enter only that password. Switching roles is a reconfigure.
- Storage charge and discharge limits are converted to percent of `WChaMax` (model 124), the reference Fronius documents for `InWRte`/`OutWRte`. The nameplate ratings are only used when a device reports no `WChaMax`.
- A device that does not answer is logged as an expected outage instead of an error, the way the quality scale asks for. A device that answers and refuses is still an error.
- Log lines no longer name the host. Diagnostics carry it redacted, and Home Assistant logs travel with bug reports.

### Fixed
- A cancelled service call during an AC-limit or power-factor write no longer leaves the control switched off. The enable flag is restored from the first register on, even while the call is being cancelled.
- Discovery publishes its result in one step and retries what it could not finish. A device that refuses a read past the end of its register map no longer fails setup with "cannot connect", a probe that fails halfway no longer leaves the poll with a meter name and no meter behind it, and completion is only reported once the components are installed.
- Nothing is retired while the picture is uncertain. An unread meter topology, an incomplete chain or a failed poll all block the entity and device cleanup, and the legacy pass no longer removes the meter devices this version builds.
- A meter that answers busy, reports a device failure or does not answer at all is probed again instead of counting as absent and losing its entities. Only a unit that answers without a SunSpec map is treated as empty.
- Components whose model has not moved keep their readings across a rediscovery, so the controls and the storage control never read a component that nothing polls. A model that has moved reloads the entry instead of being published behind the controls' back.
- Cumulative energy sensors only count a poll that actually refreshed the register. Neither a failed read nor the retained poll during the recovery window after a web write can confirm a bad reading any more.
- A meter topology confirmed after a failed one is applied even when it names the meter the entry already polls, so the household load and the meter location arrive without waiting for an unrelated reload.
- The shared SoC minimum is written to both protocols under one lock, so a concurrent maximum change cannot slip between the check and the Modbus write.
- Changing only the spelling of the host no longer deletes the stored login token.
- A timed-out lookup of the inverter's digest hash version is no longer remembered, so password login recovers instead of failing until a restart.

## 1.0.0b2

Fixes on 1.0.0b1 plus two upstream issues; no entity, unique id or option changes.

### Fixed
- The idle inverter-control state read `Normal` while its option list said `normal`, so Home Assistant refused the sensor (regression in 1.0.0b1).
- A failed AC-limit or power-factor value write left a previously active limit switched off; the enable flag is now restored and a failure to restore it is reported.
- A rate change queued behind a storage mode switch was validated against the old mode and could undo a fresh charging block; mode checks now happen under the write lock.
- The storage mode select followed what was written, not what the inverter did: the extended mode is now re-derived from the registers on every poll, a silently refused mode write is given up after three polls, and forced discharge is recognised after a restart (issue 127).
- A storage mode change writes the rate that rises first, so Charge from Grid → Block Charging no longer trips the firmware's exception 3 (issue 126).
- A meter that did not answer during discovery was treated as absent for the life of the entry; it is now probed again on every poll, and a sub-system that answers for the first time later (meter, MPPT) reloads the entry so its entities appear.
- Cumulative energy sensors: a sustained gap above 100 kWh (Home Assistant offline) is now accepted after three consecutive polls instead of freezing the sensor forever, and reading the sensor no longer counts as a poll.
- A first poll without the nameplate model fixed the storage rate maxima on 11 000 W; they now follow every later nameplate read.
- Load and grid status are only derived when both the meter and the inverter answered in the same poll.
- The storage rate numbers now go unavailable when the storage registers could not be read.
- Concurrent web API writes (SoC minimum/maximum, charge sources) are serialised; one no longer overwrites the other.
- After a rejected web login the web entities go unavailable and a write reports an error instead of doing nothing.
- The assisted Modbus setup now also switches a float register map to the integer map the integration reads.
- Configure always offers the password step, so the technician password can be added or replaced later; an empty customer password keeps the stored token.
- Changing the host in Configure/Reconfigure moves the entry's unique id with it and refuses a host another entry already serves.

## 1.0.0b1

First beta of the rewrite; the 1.0.0 release follows once the beta has run on more installations.

### Breaking
- **Enum states are now translation keys.** Every select option and every enumerated sensor state changed from an English display text to a lowercase key (shown translated in the UI): `Auto` → `auto`, `PV Charge Limit` → `pv_charge_limit`, `Charge from Grid` → `charge_from_grid`, `Block Discharging` → `block_discharging`, `Enabled`/`Disabled` → `enabled`/`disabled`, `On grid operating` → `on_grid_operating`, `Off grid` → `off_grid`, `Normal` → `normal`, `Throttled` → `throttled`, `Charge and Discharge` → `charge_and_discharge`, `Power reduction,Constant power factor` → `power_reduction_constant_power_factor`, and so on — the rule is lowercase with every non-alphanumeric run replaced by `_`. Automations, templates and dashboards that compare against the old texts (`is_state(..., "Auto")`, `select_option: "Charge from Grid"`) must use the new keys. An unmapped device code now reads `unknown` instead of `Unknown (<code>)`. Reason: hassfest only validates translation keys of the form `[a-z0-9-_]+`, so the German state texts could not be shipped otherwise.

- Minimum supported Home Assistant version is now 2026.9.0.
- The integration now requires Home Assistant's built-in `modbus` integration and connects through it via `async_get_unit` instead of opening its own Modbus TCP connection.

### Changed
- Entity translation keys derived from the 0.3 data keys (`A`, `AphA`, `Conn`, `WHRtg`, ...) are renamed to lowercase names so hassfest validates the translations; unique ids and existing entity ids are unaffected.
- A storage mode change writes the rate that rises first, so a transition such as Charge from Grid to Block Charging no longer leaves both rates at zero for an instant (refused by the firmware with exception 3, issue 126).

- The register map is discovered at runtime via SunSpec model walking through the `modbus-connection` library (models 1, 101/103, 120, 121, 122, 123, 124, 160, 201-204) instead of a fixed, hand-written register list. Storage entities are present if and only if model 124 is in the chain; meter phase count is derived from the meter model id.
- The Web API is polled on its own interval instead of once per Modbus poll, so a slow or unreachable Web API no longer stalls the Modbus poll or blocks the Modbus entities.
- A firmware update that shifts the inverter's SunSpec model chain now reloads the config entry automatically.
- Grid charge power now scales by the charge maximum and grid discharge power by the discharge maximum. 0.3 wrote each of them against the opposite register's maximum while displaying it with this one, so a written watt value and the value shown back differed whenever the two maxima did.
- The storage energy rating sensor no longer claims the measurement state class.
- The battery API mode now follows `HYB_EM_MODE` alone; a `manual` SoC mode no longer hides the mode as unknown.

### Added

- New option: "Web API update interval (seconds)" (default 60).
- Diagnostics download now includes the raw SunSpec register map, with serial numbers redacted.

### Removed

- The hand-written pymodbus client and its pymodbus version check.
- Per-value plausibility bounds; SunSpec sentinel values and scale factors are now decoded by `modbus-connection`.
