"""Unit tests for the executor's pure logic (no network, no Anthropic, no AWS calls)."""

import pytest

from app.execution.executor import AwsError, AwsExecutor, cli_preview, is_read_method


def test_is_read_method():
    assert is_read_method("describe_instances")
    assert is_read_method("list_buckets")
    assert is_read_method("get_caller_identity")
    assert not is_read_method("run_instances")
    assert not is_read_method("create_bucket")
    assert not is_read_method("terminate_instances")


def test_cli_preview():
    preview = cli_preview("ec2", "run_instances", {"ImageId": "ami-123", "MinCount": 1})
    assert preview == "aws ec2 run-instances --image-id ami-123 --min-count 1"


def test_run_read_rejects_mutating_method():
    executor = AwsExecutor()
    with pytest.raises(AwsError):
        executor.run_read("ec2", "run_instances", {})


def test_resolve_refs_whole_string_and_inline():
    executor = AwsExecutor()
    outputs = {
        "sg": {"GroupId": "sg-0abc"},
        "run": {"Instances": [{"InstanceId": "i-0def"}]},
    }
    params = {
        "SecurityGroupIds": ["{{sg.GroupId}}"],
        "InstanceId": "{{run.Instances[0].InstanceId}}",
        "Note": "sg is {{sg.GroupId}}",
    }
    resolved = executor._resolve_refs(params, outputs, {})
    assert resolved["SecurityGroupIds"] == ["sg-0abc"]
    assert resolved["InstanceId"] == "i-0def"
    assert resolved["Note"] == "sg is sg-0abc"


def test_resolve_refs_default_tokens():
    executor = AwsExecutor()
    defaults = {"subnet": "subnet-prod-a", "ami": "ami-0abc", "region": "eu-west-3"}
    params = {"SubnetId": "{{default.subnet}}", "ImageId": "{{default.ami}}"}
    resolved = executor._resolve_refs(params, {}, defaults)
    assert resolved["SubnetId"] == "subnet-prod-a"
    assert resolved["ImageId"] == "ami-0abc"


def test_resolve_refs_unknown_default_raises():
    executor = AwsExecutor()
    with pytest.raises(AwsError):
        executor._resolve_refs({"X": "{{default.missing}}"}, {}, {"subnet": "subnet-1"})


def test_resolve_refs_unknown_step_raises():
    executor = AwsExecutor()
    with pytest.raises(AwsError):
        executor._resolve_refs({"X": "{{nope.Field}}"}, {}, {})
