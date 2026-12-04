import re
from pathlib import Path
import unittest


class NavigationUiPolicyTests(unittest.TestCase):
    def setUp(self):
        here = Path(__file__).parent
        self.main = (here / 'Main.qml').read_text(encoding='utf-8')
        self.home = (here / 'HomePanel.qml').read_text(encoding='utf-8')
        self.devices = (here / 'DevicesPanel.qml').read_text(encoding='utf-8')
        self.update = (here / 'UpdatePanel.qml').read_text(encoding='utf-8')
        self.hint = (here / 'HoverHint.qml').read_text(encoding='utf-8')

    def test_home_has_single_camera_management_entry(self):
        self.assertIn('objectName: "homeAddCamera"', self.home)
        self.assertNotIn('action: "devices"', self.home, 'cameras live on the home screen, not in the menu')
        self.assertNotIn('Швидке підключення', self.home)
        self.assertNotIn('Popup{id:quick', self.home)

    def test_home_keeps_secondary_app_entry_points_compact(self):
        for label in (
            '"Що нового"',
            '"Польотні логи"',
            '"Польотний екран з симуляцією"',
            '"Налаштування станції"',
        ):
            self.assertIn(label, self.home)
        for removed in ('label: "Політ"', 'label: "Пристрої"'):
            self.assertNotIn(removed, self.home)
        # Owner (2.0.44 tests, option 1): no «Сервіс» in the menu: the firmware update is the camera card's
        # «Оновити», flashing without a network is in «+ Додати пристрій», the diagnostics in the station settings.
        self.assertNotIn('action: "service"', self.home)
        self.assertIn('diagnostics:diagnosticsPage', self.main)
        self.assertIn('onFlashRequested:{devices.close();flashPopup.open()}', self.main)
        # Owner (2026-12-02): the flight-screen setup is «Польотний екран з симуляцією» now.
        self.assertEqual(self.home.count('симуляцією'), 1, 'one entry, the flight-screen simulation')
        self.assertIn('НАЗЕМНА СТАНЦІЯ', self.home)
        self.assertIn('"⟳  Перезапустити: " + updater.availableVersion', self.home)
        header = self.home.split('НАЗЕМНА СТАНЦІЯ', 1)[1].split('МОЇ ПРИСТРОЇ', 1)[0]
        self.assertIn('objectName: "homeUpdate"', header, 'update button sits next to the build version')
        self.assertNotIn('key:"update"', self.main)
        self.assertIn('visible: updater.updateState === "available"', self.home)
        self.assertIn('visible: updater.updateState === "ready"', self.home)
        self.assertIn('onClicked: { updateAsk.close(); updater.download() }', self.home)
        self.assertNotIn('Button{text:"Оновлення"', self.home)
        self.assertIn('Shortcut{sequence:"Ctrl+Shift+D";onActivated:w.openService("")}', self.main)
        self.assertNotIn('{key:"timeline"', self.main, 'events were removed by the owner')

    def test_home_checks_for_updates_and_routes_contextual_action_to_guarded_ui(self):
        self.assertIn('Component.onCompleted: updater.check()', self.home)
        self.assertIn('onClicked: root.openUpdate()', self.home)
        self.assertIn('interval: 10 * 60 * 1000', self.home, 'new versions appear without restarting the station')
        self.assertIn(
            'updater.updateState === "idle" || updater.updateState === "error")) updater.check()',
            self.home,
            'a failed look or a failed download is tried again',
        )
        self.assertIn('onClicked: updater.install()', self.home, 'the restart question sits next to the version')
        self.assertIn('updater.progress', self.home)

    def test_home_exposes_encrypted_backup_and_restore(self):
        self.assertIn('signal openBackup()', self.home)
        self.assertIn(
            'if(key==="backup"){openHub(stationSettingsPopup,stationSettingsContent,"station");return}', self.main
        )
        self.assertIn('{key:"station",label:"Перенесення даних"', self.main, 'the copy lives in the station settings')
        self.assertIn('DataTransferPanel{onCloseRequested:stationSettingsPopup.close()}', self.main)

    def test_saved_camera_rows_are_direct_fpv_entry(self):
        self.assertIn('devicesModel.homeItems.filter', self.home)
        self.assertIn('devicesModel.items.length', self.home)
        self.assertIn('item.onboardingState!=="ready"', self.main)
        self.assertIn('devicesModel.streams.length', self.home)
        self.assertIn('enabled === true', self.home)
        self.assertIn('root.connectDevice(cameraCell.cameraId)', self.home)

    def test_devices_activation_uses_unified_fpv_handoff(self):
        self.assertIn('signal activateDevice(string deviceId)', self.devices)
        self.assertIn('root.activateDevice(selectedSaved.id)', self.devices)
        self.assertNotIn('onClicked:devicesModel.setActive(selectedSaved.id)', self.devices)
        self.assertIn('onActivateDevice:function(deviceId){devices.close();connectDevice(deviceId)}', self.main)

    def test_playback_rebuild_preserves_requested_pip(self):
        self.assertIn('var keepPip=pipEnabled&&streamWorkspace.state.pipAvailable', self.main)
        self.assertIn('videoWorkspaceRuntime.setPipEnabled(true);startSecondary()', self.main)

    def test_update_ui_uses_existing_guarded_updater_only(self):
        for call in ('updater.check()', 'updater.download()', 'updater.install()'):
            self.assertIn(call, self.update)

    def test_service_mode_does_not_duplicate_navigation_grid(self):
        self.assertIn('СЕРВІСНИЙ РЕЖИМ', self.main)
        self.assertNotIn('GridLayout{Layout.fillWidth:true;columns:4', self.main)

    def test_service_mode_hides_technical_provider_names_and_unknown_states(self):
        service = self.main.split('СЕРВІСНИЙ РЕЖИМ', 1)[1].split('Popup{\n  id:streamsPopup', 1)[0]
        for technical in ('telemetryRuntime.name', 'ext.source', 'net.transport'):
            self.assertNotIn(technical, service)
        for label in ('Поточний стан системи', 'Дані польоту:', 'Зовнішня навігація:', 'Мережеве з’єднання:'):
            self.assertIn(label, service)
        self.assertIn('states[value]||"потрібна перевірка"', self.main)

    def test_main_localizes_core_visible_surfaces(self):
        for text in (
            'ВІДЕО',
            'Основний',
            'Додатковий',
            'Поміняти місцями',
            'Дані польоту:',
            'Зовнішня навігація:',
            'Мережеве з’єднання:',
            'недоступно',
        ):
            self.assertIn(text, self.main)

    def test_navigation_stop_clears_media_sources(self):
        self.assertIn('player.source=""', self.main)
        self.assertIn('secondaryPlayer.source=""', self.main)

    def test_hover_help_delay_is_five_seconds(self):
        self.assertIn('property int delay:5000', self.hint)
        self.assertIn('showTimer.restart()', self.hint)

    def test_main_menu_is_a_single_translucent_drawer(self):
        self.assertIn('objectName: "mainMenuToggle"', self.home)
        self.assertIn('objectName: "mainMenuDrawer"', self.home)
        self.assertIn('color: theme.surface', self.home)
        actions = re.findall(r'action: "([a-z]+)", section', self.home)
        self.assertEqual(actions, ['whatsnew', 'flights', 'flightscreen', 'station', 'instructions'])

    def test_device_archive_sits_right_of_add_camera(self):
        row = self.home.split('objectName: "homeAddCamera"', 1)[1].split('Flickable {', 1)[0]
        self.assertIn('objectName: "homeArchive"', row)
        self.assertIn('kind: "archive"', row)
        self.assertIn('onClicked: archiveDialog.open()', row)
        self.assertNotIn('action: "archive"', self.home, 'not in the menu any more')

    def test_cameras_show_their_name_or_their_fixed_id(self):
        here = Path(__file__).parent
        settings = (here / 'CameraSettingsDialog.qml').read_text(encoding='utf-8')
        self.assertIn('Text { text: cameraCell.modelData.displayName;', self.home)
        self.assertIn('objectName: "cameraCode"', settings)
        self.assertIn('не змінюється', settings)
        self.assertNotIn('Вкажіть назву камери', settings, 'the name is optional')

    def test_servers_button_lists_servers_with_settings_and_add(self):
        header = self.home.split('НАЗЕМНА СТАНЦІЯ', 1)[1].split('МОЇ ПРИСТРОЇ', 1)[0]
        self.assertIn('objectName: "homeServers"', header, 'on the top panel')
        servers = header.split('objectName: "homeServers"', 1)[1]
        for name in ('serversPopup', 'serverRow', 'serverSettings', 'serverAdd'):
            self.assertIn(name, servers)
        self.assertIn('model: account.servers', servers)
        self.assertLess(servers.index('serverRow'), servers.index('serverAdd'), 'add a server under the list')
        self.assertIn('onAddServer:firstRunWizard.beginServer()', self.main)
        self.assertIn('onOpenServerSettings:w.openAccount("server")', self.main)
        self.assertIn('account.switchTo(serverSwitch.target.id)', self.home, 'switching asks first')
        self.assertIn('enabled: !account.inFlight', servers, 'never switched in flight')
        self.assertIn('onAboutToShow: groupServer.probeServers()', servers)
        self.assertIn('objectName: "serverState"', servers)
        self.assertIn('objectName: "serverInviteCopy"', servers)
        self.assertIn('account.setInFlight(connected)', self.main)
        panel = (Path(__file__).parent / 'ServerPanel.qml').read_text(encoding='utf-8')
        self.assertIn('groupServer.leaveServer()', panel)
        self.assertIn('objectName: "accountLeaveConfirm"', panel, 'leaving asks first')
        profile = (Path(__file__).parent / 'AccountPanel.qml').read_text(encoding='utf-8')
        self.assertNotIn('leaveAllServers', profile, 'servers are left one by one, in their own settings')
        self.assertIn('objectName: "accountPasswordChange"', profile, 'the password fields only when changing it')
        self.assertIn('account.removePerson(account.personId, removePassword.text)', profile)

    def test_accounts_button_lists_accounts_with_password_settings_and_add(self):
        header = self.home.split('НАЗЕМНА СТАНЦІЯ', 1)[1].split('МОЇ ПРИСТРОЇ', 1)[0]
        self.assertIn('objectName: "homeAccounts"', header, 'on the top panel, next to the servers')
        accounts = header.split('objectName: "homeAccounts"', 1)[1].split('objectName: "homeServers"', 1)[0]
        for name in ('accountsPopup', 'accountRow', 'accountSettings', 'accountAdd'):
            self.assertIn(name, accounts)
        self.assertLess(accounts.index('accountRow'), accounts.index('accountAdd'), 'add an account under the list')
        self.assertIn('account.switchAccount(target.id, switchPassword.text)', self.home, 'switching asks the password')
        self.assertIn('onAddAccount:firstRunWizard.begin(true)', self.main)
        self.assertNotIn('action: "account"', self.home, 'the menu item gave way to the accounts button')
        # Two separate windows, no tabs: the account and the current server.
        self.assertIn('Popup{id:accountSettingsPopup;', self.main)
        self.assertIn('Popup{id:serverSettingsPopup;', self.main)
        self.assertNotIn('id:accountPopup', self.main)

    def test_home_screen_has_compact_window_buttons(self):
        header = self.home.split('НАЗЕМНА СТАНЦІЯ', 1)[1].split('МОЇ ПРИСТРОЇ', 1)[0]
        self.assertIn('objectName: "windowButtons"', header, 'on the home screen itself, not in the menu')
        buttons = header.split('objectName: "windowButtons"', 1)[1]
        for name in ('windowMinimize', 'windowMaximize', 'windowScreen', 'windowQuit'):
            self.assertIn(name, buttons)
        self.assertIn('show: root.screenCount > 1', buttons, 'the display button only with a second display')
        self.assertIn('SidebarIcon {', buttons, 'pictures, not names')
        self.assertIn('onQuitRequested:w.askQuit()', self.main, 'leaving asks first')
        self.assertIn('function moveToNextScreen()', self.main)
        self.assertIn('function toggleMaximized()', self.main)

    def test_each_folder_is_set_where_its_records_are(self):
        here = Path(__file__).parent
        log = (here / 'FlightLogPanel.qml').read_text(encoding='utf-8')
        video = (here / 'RecordingPanel.qml').read_text(encoding='utf-8')
        self.assertIn('objectName: "chooseBlackBoxFolder"', log, 'the flight log folder is set in the flight log')
        self.assertNotIn('blackBox', video, 'the video tab is about video only')
        settings = (here / 'RecordingSettingsPanel.qml').read_text(encoding='utf-8')
        self.assertNotIn('dvrRuntime.setFolder', video, 'owner, 2026-12-03: set in «Налаштування станції»')
        self.assertIn('dvrRuntime.setFolder', settings)

    def test_flight_screen_settings_open_the_setup_mode(self):
        self.assertIn('onOpenFlightScreenSettings:setupSim.start()', self.main)
        self.assertIn('currentIndex:!connected&&!setupMode?0', self.main)
        self.assertIn('СИМУЛЯЦІЯ — дані не справжні', self.main)
        for name in ('setupPause', 'setupTour', 'setupClear', 'setupDone'):
            self.assertIn(f'objectName: "{name}"', self.main)
        self.assertIn('setupSim.toggleScenario(modelData.key)', self.main, 'scenarios combine')
        self.assertIn('objectName: "setupHide"', self.main, 'the banner slides down out of the way')
        self.assertIn('objectName: "setupTab"', self.main, 'a small tab brings it back')
        self.assertIn('property var t:setupMode?setupSim.telemetry:telemetryRuntime.telemetry', self.main)

    def test_home_is_my_cameras_with_one_action_per_card(self):
        self.assertEqual(self.home.count('PrimaryButton {'), 1, 'one "what to do now" button: Політ on each card')
        self.assertNotIn('homeReadiness', self.home, 'the readiness block was removed by the owner')
        self.assertNotIn('Чи все готово?', self.home)
        self.assertNotIn('homePreflight', self.home, 'Політ opens the preflight check by itself')
        self.assertIn('text: "▶  Політ"', self.home)
        self.assertIn('Додати пристрій', self.home)
        self.assertIn('"Не в мережі ("', self.home)
        self.assertIn('model: root.onlineCameras', self.home)
        self.assertIn('model: root.showOffline ? root.offlineCameras : []', self.home)
        self.assertIn(
            'if(groupServer.flights[deviceId]||updater.updateRequired||!canFly(deviceId))return;setupSim.stop();w.connectDevice(deviceId);if(connected)preflightPopup.open()',
            self.main,
        )

    def test_station_settings_hold_drones_controller_broadcast_and_transfer(self):
        self.assertIn('function openVehicleSettings(key){openStationSettings(key||"controller")}', self.main)
        self.assertNotIn('vehicleSettingsPopup', self.main)
        settings = self.main.split('title:"Налаштування станції"', 1)[1].split('onCloseRequested', 1)[0]
        self.assertNotIn('{key:"presets"', self.main, 'owner, 2026-12-03: warnings live in the OSD preset')
        for tab in ('{key:"controller"', '{key:"recording"', '{key:"broadcast"', '{key:"station"'):
            self.assertIn(tab, settings)
        # ZeroTier keeps itself working: its state lives in «Сервери», on the device card and in the device ⚙.
        self.assertIn(
            'label:"Пульт",detail:controllerActions.via==="script"?"Усі канали (скрипт)":'
            '(controllerRuntime.controllerName?controllerRuntime.controllerName:"Не підключено")',
            settings,
        )
        for moved in ('{key:"zerotier"', '{key:"osd"', '{key:"appearance"', '{key:"backup"'):
            self.assertNotIn(moved, settings)
        self.assertIn('{key:"video",label:"Відео"', self.main, 'the records live in the flight log')
        self.assertIn('if(key==="osd"){openOsdSettings();return}', self.main)

    def test_the_wheel_zooms_the_teaching_video_in_the_simulation(self):
        # The main output lies over the teaching video: its zoom steps aside while simulating.
        self.assertIn('VideoZoom { id: mainZoom; objectName: "mainVideoZoom"; enabled: !w.setupMode }', self.main)

    def test_compact_home_keeps_delayed_help_on_primary_action(self):
        self.assertIn('"Політ. " + root.flyHint(cameraCell.cameraId)', self.home)


if __name__ == '__main__':
    unittest.main()
