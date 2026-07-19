"""Tool definitions exposed to Claude. The agent decides which (if any) to call."""

AWS_READ_TOOL = {
    "name": "aws_read",
    "description": (
        "Execute a READ-ONLY AWS API call (boto3) to inspect the account and answer the user. "
        "Use it whenever you need live data — listing, describing, or getting resources. The "
        "method MUST be read-only (describe*, list*, get*, head*, lookup*). The call runs "
        "immediately and its result is returned to you so you can answer. You may call it "
        "multiple times to gather what you need."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "service": {"type": "string", "description": "boto3 service name, e.g. 'ec2', 's3', 'sts'."},
            "method": {"type": "string", "description": "boto3 client method, e.g. 'describe_instances'."},
            "parameters": {
                "type": "object",
                "description": "Keyword arguments for the call, using boto3 PascalCase keys.",
            },
            "reason": {"type": "string", "description": "Why you are making this call."},
        },
        "required": ["service", "method"],
    },
}

PROPOSE_CHANGE_TOOL = {
    "name": "propose_aws_change",
    "description": (
        "Propose a plan of MUTATING AWS operations (create/update/delete/put/run/...) for the "
        "user to confirm. Do NOT use this for read-only calls, and do NOT assume it executed — "
        "the system runs the steps only after the user approves. Look up any unknown values "
        "with aws_read FIRST (AMI ids, VPC/subnet ids, availability zones) so parameters are "
        "concrete. For a value that only exists after an earlier step in THIS plan runs, "
        "reference it as {{step_id.Field}} (e.g. {{sg.GroupId}} or "
        "{{run.Instances[0].InstanceId}})."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "summary": {"type": "string", "description": "One-sentence summary of what the plan does."},
            "risk": {
                "type": "string",
                "enum": ["MEDIUM", "HIGH"],
                "description": "HIGH for destructive/irreversible actions (delete, terminate, etc.).",
            },
            "steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "Short id used for references, e.g. 'sg'."},
                        "description": {"type": "string"},
                        "service": {"type": "string"},
                        "method": {"type": "string"},
                        "parameters": {"type": "object"},
                    },
                    "required": ["id", "description", "service", "method"],
                },
            },
        },
        "required": ["summary", "steps"],
    },
}

TOOLS = [AWS_READ_TOOL, PROPOSE_CHANGE_TOOL]
