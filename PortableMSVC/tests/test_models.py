"""PipelineConfig.validate 校验分支覆盖。"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from app.core.models import PipelineConfig


class ValidateTest(unittest.TestCase):
    """每个非法字段都应产出对应错误，合法配置返回空列表。"""

    def test_default_valid(self):
        self.assertEqual(PipelineConfig(output_dir=Path(".")).validate(), [])

    def test_unknown_vs(self):
        errors = PipelineConfig(output_dir=Path("."), vs="2019").validate()
        self.assertTrue(any("VS 版本" in e for e in errors), errors)

    def test_unknown_host(self):
        errors = PipelineConfig(output_dir=Path("."), host="mips").validate()
        self.assertTrue(any("主机架构" in e for e in errors), errors)

    def test_empty_targets(self):
        errors = PipelineConfig(output_dir=Path("."), targets=[]).validate()
        self.assertIn("至少需要选择一个目标架构", errors)

    def test_unknown_target(self):
        errors = PipelineConfig(output_dir=Path("."), targets=["mips"]).validate()
        self.assertTrue(any("目标架构" in e for e in errors), errors)

    def test_blank_output_dir(self):
        errors = PipelineConfig(output_dir=Path(" ")).validate()
        self.assertIn("输出目录不能为空", errors)

    def test_output_path_too_long(self):
        errors = PipelineConfig(output_dir=Path("a" * 200)).validate()
        self.assertTrue(any("路径过长" in e for e in errors), errors)

    def test_output_path_reasonable(self):
        self.assertEqual(PipelineConfig(output_dir=Path(".")).validate(), [])

    def test_output_path_resolve_failure_falls_back_to_raw(self):
        """路径无法 resolve（如被占用/权限异常）时退回原始字符串判断，不抛错。"""
        with mock.patch("app.core.models.Path.resolve", side_effect=OSError("bad path")):
            errors = PipelineConfig(output_dir=Path(".")).validate()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
