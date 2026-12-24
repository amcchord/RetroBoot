"""Runtime Windows accelerator policy, independent of this test host's KVM."""
import os
import stat
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import helpers
from test_winpc import _make_win_machine, _make_x86_pkg
from retroboot import machines, winpc_accel as accel
from retroboot.config import Paths


class WindowsAcceleration(unittest.TestCase):
    def setUp(self):
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        _make_x86_pkg(root, features=[accel.FEATURE, "voodoo2"])
        paths = Paths(root)
        paths.ensure()
        machine = _make_win_machine(root)
        machine.meta["source"]["template_id"] = "win-98-base-v4"
        argv = machines.build_argv(machine, {}, paths, None, machines.LaunchOptions())
        self.spec = machines.launch_spec(machine, argv, paths, "test", {}, "rbguest", "retroboot")
        self.argv = argv
        env = patch.dict(os.environ, {"RETROBOOT_WINPC_ACCEL": "auto"})
        env.start()
        self.addCleanup(env.stop)

    def test_alder_lake_n_cpuinfo(self):
        cpu = "vendor_id \t: GenuineIntel\ncpu family : 6\nmodel\t: 190\nmodel name : Intel N100"
        with patch.object(accel.Path, "read_text", return_value=cpu) as info:
            self.assertTrue(accel._alder_lake_n())
            for other in (cpu.replace("190", "142"), cpu.replace("GenuineIntel", "AuthenticAMD"), ""):
                info.return_value = other
                self.assertFalse(accel._alder_lake_n())
            info.side_effect = OSError()
            self.assertFalse(accel._alder_lake_n())

    @patch.object(accel, "kvm_group", return_value=992)
    def test_default_and_idle_package(self, probe):
        for suffix in ("", ",x-rb-irq-poll=on"):
            argv = self.argv.copy()
            argv[argv.index("-cpu") + 1] += suffix
            chosen, group = accel.select(dict(self.spec, argv=argv))
            self.assertEqual(group, 992)
            self.assertEqual(chosen[1:5], ["-accel", "kvm", "-accel", argv[2]])
            self.assertIn("pentium2" + suffix + ",vendor=GenuineIntel", chosen)
            self.assertIn("voodoo2,gl=on,addr=0x3,x-ordered-fifo=on", chosen)
            self.assertNotIn("kvm", argv)
            self.assertIn("voodoo2,gl=on,addr=0x3", argv)

    @patch.object(accel, "kvm_group", return_value=992)
    @patch.object(accel, "_alder_lake_n", return_value=False)
    def test_radeon_timer_with_factory_launch_spec(self, alder_lake_n, probe):
        from retroboot import roms, winpc
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        features = [accel.FEATURE, "voodoo2", winpc.RADEON_FEATURE,
                    winpc.RB_DISPLAY_FEATURE, accel.RADEON_TIMER]
        _make_x86_pkg(root, features=features)
        paths = Paths(root)
        paths.ensure()
        roms.RomManager(paths.roms_dir).add_bytes(helpers.pc_radeon_rom(), roms.RADEON_PC_KIND)
        machine = _make_win_machine(root)
        machine.meta["source"]["template_id"] = "win-98-mega-deluxe-v5"
        machine.meta["template"]["win9xDisplay"] = "radeon7000"
        argv = machines.build_argv(machine, {}, paths, None, machines.LaunchOptions())
        spec = machines.launch_spec(machine, argv, paths, "test", {}, "rbguest", "retroboot")
        original = argv.copy()
        timer = "isa-i8259.x-rb-defer-ticks=on"
        for setting in ("auto", "kvm"):
            result, gid = accel.select(dict(spec, winpc_accel=setting))
            self.assertEqual(gid, 992)
            self.assertEqual(result[1:7], ["-accel", "kvm,kernel-irqchip=split",
                                          "-global", timer, "-accel", argv[2]])
            self.assertIn(accel.VOODOO_GL + ",x-ordered-fifo=on", result)
        alder_lake_n.return_value = True
        for setting in ("auto", "kvm"):
            result, gid = accel.select(dict(spec, winpc_accel=setting))
            self.assertEqual(gid, 992)
            self.assertEqual(result[1:5], ["-accel", "kvm", "-accel", argv[2]])
            self.assertNotIn(timer, result)
            self.assertIn(accel.VOODOO_GL + ",x-ordered-fifo=on", result)
        alder_lake_n.return_value = False
        self.assertEqual(argv, original)
        self.assertEqual(accel.select(dict(spec, winpc_accel="tcg")), (argv, None))
        with patch.object(accel, "kvm_group", return_value=None):
            self.assertEqual(accel.select(spec), (argv, None))
        older = dict(spec, winpc_template="win-98-mega-deluxe-v4", winpc_accel="kvm")
        chosen, _ = accel.select(older)
        self.assertEqual(chosen[1:3], ["-accel", "kvm"])
        self.assertNotIn(timer, chosen)
        with patch.object(winpc, "package_features", return_value=set(features)):
            # A standard VGA machine must keep standard KVM on a new package.
            self.assertEqual(accel.select(self.spec)[0][1:3], ["-accel", "kvm"])
        for missing in (winpc.RADEON_FEATURE, winpc.RB_DISPLAY_FEATURE, accel.RADEON_TIMER):
            old = (set(features) - {missing}) | {"x86-defer-ticks-1"}
            with patch.object(winpc, "package_features", return_value=old):
                chosen, _ = accel.select(spec)
                self.assertEqual(chosen[1:3], ["-accel", "kvm"])
                self.assertNotIn(timer, chosen)

    @patch.object(accel, "kvm_group", return_value=992)
    def test_other_guests_and_nonstandard_modes_keep_original_argv(self, probe):
        for override in (
            dict(guest_os="win95"), dict(guest_os="win311"), dict(family="powermac"),
            dict(winpc_accel="tcg"), dict(winpc_accel="bad"),
            dict(winpc_template="win-98-deluxe-v6"), dict(winpc_template="win-98-mega-deluxe-v2"),
            dict(winpc_template=None), dict(winpc_template="win-98-base-v1"),
            dict(run_as=None), dict(run_as="other"),
            dict(package=dict(self.spec["package"], verify=[])),
            dict(argv=["/other/bin/qemu-system-i386", *self.argv[1:]]),
            dict(argv=self.argv + ["-smp", "2"]), dict(argv=self.argv + ["-vnc", "none"]),
            dict(argv=[x.replace("order=cd", "once=d,order=dc") for x in self.argv]),
            dict(argv=[x.replace("pentium2", "486") for x in self.argv]),
            dict(argv=[x.replace("voodoo2,gl=on", "voodoo2,gl=off") for x in self.argv]),
            dict(argv=[x.replace("voodoo2,gl=on,addr=0x3", "voodoo2,gl=on,addr=0x4") for x in self.argv]),
        ):
            spec = dict(self.spec, **override)
            self.assertEqual(accel.select(spec), (spec["argv"], None))
        with patch.object(accel.winpc, "package_features", return_value=set()):
            self.assertEqual(accel.select(self.spec), (self.argv, None))
        with patch.dict(os.environ, {"RETROBOOT_WINPC_ACCEL": "tcg"}):
            self.assertEqual(accel.select(self.spec), (self.argv, None))
        probe.assert_not_called()

    @patch.object(accel, "kvm_group", return_value=992)
    def test_vga_only(self, probe):
        argv = self.argv.copy()
        i = argv.index("voodoo2,gl=on,addr=0x3")
        del argv[i-1:i+1]
        chosen, group = accel.select(dict(self.spec, argv=argv))
        self.assertEqual(group, 992)
        self.assertIn("kvm", chosen)
        self.assertFalse(any("voodoo2" in arg for arg in chosen))

    @patch.object(accel, "kvm_group", return_value=992)
    def test_prefer_hardware_still_requires_a_supported_pc(self, probe):
        for key in ("win-98-base-v4", "win-98-deluxe-v9", "win-98-mega-deluxe-v5"):
            spec = dict(self.spec, winpc_template=key, winpc_accel="auto")
            self.assertEqual(accel.select(spec)[1], 992)
            self.assertEqual(accel.select(dict(spec, winpc_accel="tcg")), (self.argv, None))
        for key in accel.WIN98_IMAGES:
            spec = dict(self.spec, winpc_template=key, winpc_accel="kvm")
            self.assertEqual(accel.select(spec)[1], 992)
            self.assertIsNone(accel.select(dict(spec, guest_os="win95"))[1])
            self.assertIsNone(accel.select(dict(spec, winpc_template=None))[1])
        probe.return_value = None
        self.assertEqual(accel.select(spec), (self.argv, None))

    def test_device_and_architecture(self):
        for flags in ("vmx", "svm"):
            self.assertTrue(accel.physical_x86("flags : fpu " + flags))
            self.assertFalse(accel.physical_x86("flags : hypervisor " + flags))
        self.assertFalse(accel.physical_x86("flags : fpu"))
        self.assertFalse(accel.physical_x86(""))
        with patch.object(accel.platform, "system", return_value="Linux"), \
                patch.object(accel.platform, "machine", return_value="aarch64") as arch, \
                patch.object(accel.Path, "read_text", return_value="flags : fpu vmx"), \
                patch.object(accel.Path, "exists", return_value=False), \
                patch.object(accel.grp, "getgrnam", return_value=SimpleNamespace(gr_gid=992)), \
                patch.object(accel.Path, "lstat") as device:
            self.assertIsNone(accel.kvm_group())
            arch.return_value = "x86_64"
            dev = SimpleNamespace(st_gid=992, st_uid=0, st_mode=stat.S_IFCHR | 0o660)
            device.return_value = dev
            self.assertEqual(accel.kvm_group(), 992)
            dev.st_gid = 991
            self.assertIsNone(accel.kvm_group())
            device.side_effect = FileNotFoundError()
            self.assertEqual(accel.select(self.spec), (self.argv, None))

    @patch.object(accel, "kvm_group", return_value=992)
    def test_kvm_access_is_limited_to_the_verified_qemu_child(self, probe):
        import asyncio
        from unittest.mock import AsyncMock, Mock
        from retroboot import launcher

        for verify, extra, expect_kvm in ((True, [], True), (False, [], False),
                                          (True, ["-no-reboot"], False)):
            run = launcher.Launcher(self.spec, Mock(), verify=verify)
            run._user = lambda: (SimpleNamespace(pw_uid=988, pw_gid=988), [29, 44])
            run._prepare_paths = Mock()
            run._developer_extra_args = lambda: extra
            audio_groups = []

            async def audio(spec, env, credentials):
                audio_groups.extend(credentials["extra_groups"])
                return ["-vnc", "unix:audio,audiodev=snd0"]

            spawn = AsyncMock(side_effect=OSError("stop at spawn"))
            with patch.object(launcher, "guest_audio_args", audio), \
                    patch.object(asyncio, "create_subprocess_exec", spawn):
                self.assertEqual(asyncio.run(run.run()), 1)
            self.assertEqual(audio_groups, [29, 44])
            args, kwargs = spawn.call_args
            self.assertEqual(992 in kwargs["extra_groups"], expect_kvm)
            self.assertEqual("kvm" in args, expect_kvm)
            self.assertIn("unix:audio,audiodev=snd0", args)
