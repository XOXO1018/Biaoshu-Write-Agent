"""Builder validate_context() 单元测试。"""
import pytest

from app.generation.builders.service_team_builder import ServiceTeamBuilder
from app.generation.builders.performance_cases_builder import PerformanceCasesBuilder
from app.generation.builders.p2p_response_builder import P2pResponseBuilder
from app.generation.builders.local_service_builder import LocalServiceBuilder


class TestServiceTeamValidation:
    def setup_method(self):
        self.builder = ServiceTeamBuilder()

    def test_valid_context_passes(self):
        ctx = {
            "service_team": {
                "roster": [{"name": "张三", "role": "项目负责人"}],
                "table_index": 27,
                "column_mapping": {"0": {"field": "_seq"}, "1": {"field": "name"}},
                "proof_anchor_indexes": [1800, 1805],
            }
        }
        assert self.builder.validate_context(ctx) == []

    def test_missing_service_team(self):
        errors = self.builder.validate_context({})
        assert any("缺少" in e and "service_team" in e for e in errors)

    def test_table_index_not_int(self):
        ctx = {"service_team": {"roster": [{"name": "A"}], "table_index": "8"}}
        errors = self.builder.validate_context(ctx)
        assert any("table_index" in e and "int" in e for e in errors)

    def test_column_mapping_key_not_int_string(self):
        ctx = {
            "service_team": {
                "roster": [{"name": "A"}],
                "column_mapping": {"name": {"field": "name"}},
            }
        }
        errors = self.builder.validate_context(ctx)
        assert any("列号" in e for e in errors)

    def test_column_mapping_value_not_dict(self):
        ctx = {
            "service_team": {
                "roster": [{"name": "A"}],
                "column_mapping": {"1": "name"},
            }
        }
        errors = self.builder.validate_context(ctx)
        assert any("field" in e for e in errors)

    def test_roster_not_list(self):
        ctx = {"service_team": {"roster": "张三"}}
        errors = self.builder.validate_context(ctx)
        assert any("roster" in e and "list" in e for e in errors)

    def test_proof_anchor_indexes_not_int(self):
        ctx = {"service_team": {"roster": [{"name": "A"}], "proof_anchor_indexes": ["1800"]}}
        errors = self.builder.validate_context(ctx)
        assert any("proof_anchor_indexes" in e for e in errors)


class TestPerformanceCasesValidation:
    def setup_method(self):
        self.builder = PerformanceCasesBuilder()

    def test_valid_context_passes(self):
        ctx = {
            "performance_cases": {
                "cat1": [{"client": "交通银行", "contract_title": "合同"}],
                "cat2": [],
                "case_table_config": {
                    "cat1_table_index": 28,
                    "column_mapping": {"1": {"field": "contract_name"}},
                },
                "field_mapping": {"contract_name": "contract_title"},
            }
        }
        assert self.builder.validate_context(ctx) == []

    def test_missing_performance_cases(self):
        errors = self.builder.validate_context({})
        assert any("缺少" in e for e in errors)

    def test_cat1_table_index_at_top_level(self):
        ctx = {
            "performance_cases": {
                "cat1": [{"client": "A"}],
                "cat1_table_index": 28,
            }
        }
        errors = self.builder.validate_context(ctx)
        assert any("顶层" in e and "case_table_config" in e for e in errors)

    def test_column_mapping_at_top_level(self):
        ctx = {
            "performance_cases": {
                "cat1": [{"client": "A"}],
                "column_mapping": {"1": {"field": "x"}},
            }
        }
        errors = self.builder.validate_context(ctx)
        assert any("顶层" in e for e in errors)

    def test_case_table_config_index_not_int(self):
        ctx = {
            "performance_cases": {
                "cat1": [{"client": "A"}],
                "case_table_config": {"cat1_table_index": "28"},
            }
        }
        errors = self.builder.validate_context(ctx)
        assert any("int" in e for e in errors)

    def test_column_mapping_key_not_int_string(self):
        ctx = {
            "performance_cases": {
                "cat1": [{"client": "A"}],
                "case_table_config": {
                    "cat1_table_index": 28,
                    "column_mapping": {"contract_name": {"field": "contract_name"}},
                },
            }
        }
        errors = self.builder.validate_context(ctx)
        assert any("列号" in e for e in errors)

    def test_both_cat_empty(self):
        ctx = {"performance_cases": {"cat1": [], "cat2": []}}
        errors = self.builder.validate_context(ctx)
        assert any("同时为空" in e for e in errors)


class TestP2pResponseValidation:
    def setup_method(self):
        self.builder = P2pResponseBuilder()

    def test_valid_context_passes(self):
        ctx = {"p2p_response": {"rows": [{"requirement": "x", "response": "y"}]}}
        assert self.builder.validate_context(ctx) == []

    def test_missing_p2p_response(self):
        errors = self.builder.validate_context({})
        assert any("缺少" in e for e in errors)

    def test_rows_not_list(self):
        ctx = {"p2p_response": {"rows": "invalid"}}
        errors = self.builder.validate_context(ctx)
        assert any("rows" in e for e in errors)


class TestLocalServiceValidation:
    def setup_method(self):
        self.builder = LocalServiceBuilder()

    def test_valid_context_passes(self):
        ctx = {"local_service": {"paragraphs": ["内容"]}}
        assert self.builder.validate_context(ctx) == []

    def test_missing_local_service(self):
        errors = self.builder.validate_context({})
        assert any("缺少" in e for e in errors)

    def test_local_service_not_dict(self):
        ctx = {"local_service": "invalid"}
        errors = self.builder.validate_context(ctx)
        assert any("dict" in e for e in errors)
