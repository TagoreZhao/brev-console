"""Offline examples from the Mac app; no API, SSH, or config writes."""
from .brev_core import Instance, Machine

ORGS = ['acme-research', 'vision-lab', 'llm-infra']
MACHINES = [
    Machine('n2d-highcpu-2', 'demo', 0.05, '', 0, '', 2, '2 GiB', 'gcp', True, '', 0.00014, '7m0s'),
    Machine('n2d-standard-8', 'demo', 0.27, '', 0, '', 8, '32 GiB', 'gcp', True, '', 0.00014, '7m0s'),
    Machine('m8g.4xlarge', 'demo', 0.72, '', 0, '', 16, '64 GiB', 'aws', True, '', 0.00014, '7m0s'),
    Machine('g4dn.xlarge', 'demo', 0.53, 'T4', 1, '16GiB', 4, '16 GiB', 'aws', True, '', 0.00014, '7m0s'),
    Machine('g2-standard-8:nvidia-l4:1', 'demo', 0.85, 'L4', 1, '24GiB', 8, '32 GiB', 'gcp', True, '', 0.00014, '7m0s'),
    Machine('gpu_1x_a10', 'demo', 0.9, 'A10', 1, '24GiB', 30, '200 GiB', 'lambda-labs', False, '1.4TiB', 0.00014, '10m0s'),
    Machine('g6e.xlarge', 'demo', 1.86, 'L40S', 1, '48GiB', 4, '32 GiB', 'aws', True, '', 0.00014, '7m0s'),
    Machine('a100-80gb.1x', 'demo', 1.98, 'A100', 1, '80GiB', 12, '85 GiB', 'gcp', True, '', 0.00014, '7m0s'),
    Machine('a100-80gb.2x', 'demo', 3.96, 'A100', 2, '80GiB', 24, '170 GiB', 'gcp', True, '', 0.00014, '7m0s'),
    Machine('gpu_1x_h100_pcie', 'demo', 4.55, 'H100', 1, '80GiB', 26, '200 GiB', 'lambda-labs', False, '1TiB', 0.00014, '10m0s'),
    Machine('gpu-h100-sxm.1gpu-16vcpu-200gb', 'demo', 5.4, 'H100', 1, '80GiB', 16, '200 GiB', 'nebius', True, '', 0.00014, '7m0s'),
    Machine('gpu-h200-sxm.1gpu-16vcpu-200gb', 'demo', 5.4, 'H200', 1, '141GiB', 16, '200 GiB', 'nebius', True, '', 0.00014, '7m0s'),
    Machine('gpu-h100-sxm.8gpu-128vcpu-1600gb', 'demo', 43.2, 'H100', 8, '80GiB', 128, '1600 GiB', 'nebius', True, '1000GiB', 0.00014, '7m0s'),
]


def rows(org):
    examples = {
        'acme-research': [
            ('k3v9x2mpa', 'llama-sft-8xh100', 'RUNNING', 'gpu-h100-sxm.8gpu-128vcpu-1600gb', '8× H100', 43.2, 'mine'),
            ('p7q2w8zrt', 'eval-harness', 'RUNNING', 'a100-80gb.1x', '1× A100', 1.98, 'mine'),
            ('d4n6b1yhs', 'rl-rollouts', 'STARTING', 'a100-80gb.2x', '2× A100', 3.96, 'mine'),
            ('m2c8f5tlq', 'data-prep', 'RUNNING', 'n2d-standard-16', '—', 0.54, 'shared'),
            ('w9e3r7ukj', 'notebook-dev', 'STOPPED', 'g2-standard-16:nvidia-l4:1', '1× L4', 0.85, 'mine'),
            ('a6s1g4hvo', 'ablation-sweep', 'STOPPED', 'a100-80gb.4x', '4× A100', 7.92, 'shared'),
            ('z5x0c2nbi', 'teammate-sandbox', 'RUNNING', 'gpu-h200-sxm.1gpu-16vcpu-200gb', '1× H200', 5.4, 'other'),
        ],
        'vision-lab': [
            ('q1w2e3r4t', 'diffusion-ft', 'RUNNING', 'gpu-h100-sxm.4gpu-64vcpu-800gb', '4× H100', 21.6, 'mine'),
            ('y5u6i7o8p', 'label-tool', 'STOPPED', 'n2d-highmem-8', '—', 0.45, 'mine'),
        ],
        'llm-infra': [
            ('f9g8h7j6k', 'inference-gw', 'RUNNING', 'g6e.12xlarge', '2× L40S', 10.49, 'mine'),
            ('l5z4x3c2v', 'kv-cache-bench', 'RUNNING', 'gpu-h100-sxm.1gpu-16vcpu-200gb', '1× H100', 5.4, 'shared'),
            ('b1n2m3a4s', 'ci-runner', 'STOPPED', 'c3-highmem-4', '—', 0.34, 'mine'),
        ],
    }
    return [Instance(org, *r, host='demo.invalid', authorized=True) for r in examples[org]]
