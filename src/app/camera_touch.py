"""«May this camera be touched now?» One answer for everything that may cut a flying drone's link or restart its camera:
preparation, the station's keys, the tunnel, «Оновити» / the stock firmware, a reboot (audit 2.1.48 F4, F5, F9).

Asked in this order: this station's own arm state, the group's list of flights, and on the camera itself the fresh notes
every station leaves there (camera_guard): one file a station, the single old file of stations up to 2.1.48 too. Any
fresh «armed=1» stops the work; «u» (a station that does not know) does not: two PCs at home would block each other."""

from camera_agent_wire import NOTE_FRESH_S, STATION_NOTE


def notes_command(station: str, own: bool) -> str:
    """Prints «flying» when a fresh note on the camera says a drone is armed. own=False: this station's own note does
    not count (it knows by now that the drone is disarmed)."""
    return (
        f"uh_touch={station or 0}; uh_now=$(cut -d. -f1 /proc/uptime); "
        f"for uh_f in {STATION_NOTE} {STATION_NOTE}.*; do "
        '[ -f "$uh_f" ] && grep -qx armed=1 "$uh_f" || continue; '
        + ("" if own else '[ "$(sed -n "s/^id=//p" "$uh_f")" = "$uh_touch" ] && continue; ')
        + 'uh_at=$(sed -n "s/^at=//p" "$uh_f"); '
        "case \"$uh_at\" in ''|*[!0-9]*) continue;; esac; "
        f"[ $((uh_now - uh_at)) -le {NOTE_FRESH_S} ] && {{ echo flying; break; }}; done; true"
    )


class CameraTouch:
    def __init__(self, armed=lambda: None, flown_by=lambda device_id: "", station=lambda: ""):
        self._armed, self._flown_by, self._station = armed, flown_by, station

    def why(self, device_id) -> str:
        """Known without asking the camera: "" = it may be touched, "armed" = this station's drone is (or may be) in the
        air, "flying" = somebody else of the group flies this camera."""
        if self._armed() is True:
            return "armed"
        return "flying" if self._flown_by(device_id) else ""

    def look(self, session) -> str:
        """The notes on the camera, in the same login as the work: "" or "flying"."""
        _, out = session.run(notes_command(self._station(), own=self._armed() is not False))
        return "flying" if "flying" in str(out or "").split() else ""

    def now(self, device_id, session) -> str:
        """Both, right before the step that matters."""
        return self.why(device_id) or self.look(session)
