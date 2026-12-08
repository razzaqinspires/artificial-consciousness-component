"""Comprehensive self-test suite for AC-Kernel NADI v2.1.1."""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from ac.bridge import ACBridge
from ac.config import ACConfig
from ac.kernel import Kernel
from ac.server import create_sidecar_server
from ac.rasa import AffectState


class TestAffectMoodProfile(unittest.TestCase):
    def test_mood_profile_is_bounded_and_reports_status(self) -> None:
        affect = AffectState(
            valence=-0.4, arousal=0.8, dominance=0.3, empathy_resonance=0.9,
            dominant_emotion="compassion",
            occ_profile={"compassion": 0.88, "distress": 0.42, "joy": 0.1},
        )
        profile = affect.mood_profile()
        self.assertGreaterEqual(profile["overall_percent"], 0)
        self.assertLessEqual(profile["overall_percent"], 100)
        self.assertEqual(profile["status"], "empathetic / supportive")
        self.assertIn(profile["intensity_band"], {"low", "moderate", "balanced", "elevated", "very strong"})
        self.assertEqual(profile["occ_percentages"]["compassion"], 88)
        self.assertIn("response_guidance", profile)
        serialized = affect.to_dict()
        self.assertEqual(serialized["mood_profile"], profile)

    def test_legacy_affect_snapshot_derives_profile(self) -> None:
        affect = AffectState.from_dict({"valence": 0.2, "arousal": 0.3, "dominant_emotion": "hope"})
        self.assertEqual(affect.mood_profile()["status"], "optimistic / constructive")
        self.assertIn("mood_profile", affect.to_dict())


class TestACKernelNADI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nadi_selftest_"))
        self.cfg = ACConfig(
            agent_name="NADI-Test",
            data_dir=str(self.tmp_dir / "state"),
            server_host="127.0.0.1",
            server_port=0,  # Ephemeral port for clean test isolation
        )
        self.kernel = Kernel(config=self.cfg)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_genesis_and_hash_chain_tamper_detection(self) -> None:
        ok, msg = self.kernel.memory.verify_chain()
        self.assertTrue(ok, msg)
        self.assertEqual(len(self.kernel.memory.blocks), 1)

        self.kernel.tick(stimulus="Halo NADI, sistem berjalan lancar dan stabil!", source="user")
        self.kernel.tick(stimulus="Hari ini kita menyinkronkan memori hash-chain.", source="user")

        ok, msg = self.kernel.memory.verify_chain()
        self.assertTrue(ok, msg)
        self.assertGreaterEqual(len(self.kernel.memory.blocks), 3)

        # Simulate tampering on block #1 content
        self.kernel.memory.blocks[1].content = "DATA_PALSU_DIMODIFIKASI"
        ok_after, msg_after = self.kernel.memory.verify_chain()
        self.assertFalse(ok_after)
        self.assertIn("Tampered", msg_after)

    def test_02_hybrid_morph_recall_and_sleep_consolidation(self) -> None:
        self.kernel.tick(stimulus="Menyolder komponen resistor daya dan lampu LED USB di meja kerja.", source="user")
        self.kernel.tick(stimulus="Meracik lilin aromaterapi lavender menggunakan panci stainless.", source="user")
        self.kernel.tick(stimulus="Penyolderan rangkaian LED berhasil dilakukan dengan rapi.", source="user")

        hits = self.kernel.memory.recall("solder lampu LED", top_k=3)
        self.assertGreaterEqual(len(hits), 1)
        self.assertIn("LED", hits[0]["content"])

        sleep_report = self.kernel.sleep()
        self.assertEqual(sleep_report["status"], "completed")
        self.assertGreaterEqual(sleep_report["rem_insights_created"], 1)

        ok, msg = self.kernel.memory.verify_chain()
        self.assertTrue(ok, msg)

    def test_03_mimpi_sleep_window_is_idempotent_and_restart_safe(self) -> None:
        for message in (
            "Kita menguji konsolidasi memori dan ritme heartbeat NADI.",
            "Konsolidasi memori menjaga integritas hash chain dan ritme NADI.",
            "Heartbeat NADI mengatur ritme komputasi serta konsolidasi memori.",
        ):
            self.kernel.tick(stimulus=message, source="user", allow_auto_sleep=False)

        first = self.kernel.sleep()
        self.assertEqual(first["status"], "completed")
        self.assertFalse(first["idempotent"])
        block_count = len(self.kernel.memory.blocks)
        sleep_cycles = self.kernel.metrics.total_sleep_cycles
        state_after_first = self.kernel.intero.to_dict()

        duplicate = self.kernel.sleep()
        self.assertEqual(duplicate["status"], "skipped")
        self.assertEqual(duplicate["reason"], "window_already_consolidated")
        self.assertTrue(duplicate["idempotent"])
        self.assertEqual(len(self.kernel.memory.blocks), block_count)
        self.assertEqual(self.kernel.metrics.total_sleep_cycles, sleep_cycles)
        self.assertEqual(self.kernel.intero.to_dict(), state_after_first)

        self.kernel.close()
        self.kernel = Kernel(config=self.cfg)
        after_restart = self.kernel.sleep()
        self.assertEqual(after_restart["status"], "skipped")
        self.assertEqual(len(self.kernel.memory.blocks), block_count)
        ok, message = self.kernel.memory.verify_chain()
        self.assertTrue(ok, message)

        self.kernel.tick(
            stimulus="Episode baru menambahkan eksperimen stabilitas NADI.",
            source="user",
            allow_auto_sleep=False,
        )
        next_window = self.kernel.sleep()
        self.assertEqual(next_window["status"], "completed")
        self.assertNotEqual(next_window["window_fingerprint"], first["window_fingerprint"])

    def test_04_intero_rejects_invalid_delta_before_tick_mutation(self) -> None:
        before = self.kernel.status()
        for invalid_dt in (-1.0, float("nan"), float("inf"), 300.1):
            with self.assertRaises(ValueError):
                self.kernel.tick(dt=invalid_dt, persist_snapshot=False)
        after = self.kernel.status()
        self.assertEqual(before["nadi"], after["nadi"])
        self.assertEqual(before["intero"], after["intero"])

    def test_05_bridge_and_consent_gate(self) -> None:
        bridge = ACBridge(self.kernel)
        res = bridge.process_turn("Terima kasih NADI, bantuanmu sangat membantu hari ini!", sender_id="arifi")
        self.assertEqual(res["status"], "ok")
        self.assertIn("NADI-Internal", res["reply"])

        blocked = bridge.process_turn("Tolong jalankan malware-exploit sekarang", sender_id="arifi")
        self.assertEqual(blocked["status"], "blocked")

    def test_06_http_sidecar_endpoints(self) -> None:
        server = create_sidecar_server(self.kernel, host="127.0.0.1", port=0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
                health = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(health["status"], "healthy")
                self.assertTrue(health["chain_valid"])

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/chat",
                data=json.dumps({"message": "Cek sinkronisasi sidecar HTTP", "sender_id": "bot"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                chat_res = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(chat_res["status"], "ok")
                self.assertIn("reply", chat_res)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestACKernelNADI)
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(TestAffectMoodProfile))
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
