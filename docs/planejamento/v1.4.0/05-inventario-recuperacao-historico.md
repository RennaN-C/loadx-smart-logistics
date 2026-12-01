# Inventário de recuperação do histórico — 01/12/2026

Base conferida: `06431fe8d74def550ff956fed1eaf0d009289f91` (PR #515). Este inventário registra os heads anteriores à reorganização, não certifica equivalência integral de cada patch. Preservar as referências por tags antes de apagar branches. Não reaplicar migrations antigas nem mesclar branches divergentes automaticamente.

| Branch | Commit original |
| --- | --- |
| `desenvolvimento` | `06431fe8d74def550ff956fed1eaf0d009289f91` |
| `docs/g05c-rollout` | `01caddcb0f5a0dfda82dae8de141b1cf256cebd4` |
| `feat/identity-company-selector` | `961656d3daef5e14c89b74078a43848c23f23790` |
| `feat/identity-context-rbac` | `7288f228234221f8164fed06f7543f220c084080` |
| `feat/identity-context-resolution` | `1c0ade02c8f636915b7fa42536b9f324e0c7b291` |
| `feat/identity-session-context-replacement` | `b1904864934d58574a94e2171a1a48aca7e43dd3` |
| `feat/loxi-diagnostic-organization` | `697c2bdd9a0c85b95a9e0e8342f5ae2de82876b7` |
| `feat/platform-admin-experience` | `36631df5dfd9c0fc6bf706e39e25a18fe345cb06` |
| `feat/platform-owner-bootstrap` | `74894ca7845baa11ed5e3bb179fb33e3512d7059` |
| `feat/tenancy-g02-customers-products` | `a9dd1ec2521c8525661d9dde804b010ee195d8dc` |
| `feat/tenancy-g03-fleet-registry` | `5b5ba57e62712c2e155da2fe621d367ea561a4ab` |
| `feat/tenancy-g03b2-document-types` | `b3dd6311e51f56b2e5bd37516ca552bab7189c0b` |
| `feat/tenancy-g05c-contract` | `95ce86cfdce505b318792c3adf597a9ffbf815f7` |
| `feat/tenancy-g05c-expand` | `4baa52def6e48f8dc475dbfff884646cb9247409` |
| `feat/tenancy-g06a-distributions` | `73a6d15df57a8fc561364de0cca6d22226a269e9` |
| `feat/tenancy-g06b-loading` | `817d13d57df7cbc8e2c96ea958c0b126f4b93cc9` |
| `feat/tenancy-g07a-trips` | `d9040dc18100abe76e8998494a0cbdfc7bb532d4` |
| `feat/tenancy-g09-offline-reconciliation` | `0c4733db9527060e36a94ddb1fe3146eb11f286a` |
| `feat/tenancy-g10-outbox-admission` | `7cdf3e12e6b7d597e644fbde0137bc4d5502a8b4` |
| `feat/tenancy-g10c-preferences` | `f2de3d1f5a7dc02b4212d60324697fd0696d9890` |
| `feat/tenancy-g11-import-admission` | `1c1fdb37477f206ce9b61bddfe75a9e215f174e6` |
| `feat/tenancy-g11-persistence` | `e7f16bdd4a35a91151838e9ac649c6af1f2f559a` |
| `feat/tenancy-reports-context` | `d8ef35f733a30b0cd232e489e4102b6daa27aab0` |
| `feat/3d-planner-professional` | `8920e982f8388e46ec142236c23c5142e177fc00` |
| `main` | `e0ffd958b403b3c489b4972cc8c4812f5feb7680` |
| `test/local-multiorg-homolog` | `18e402106b07d305d820ad974837ecce095c1b08` |

## Recuperação

- G05-C: runbook histórico recuperado de `01caddcb0f5a0dfda82dae8de141b1cf256cebd4`; instruções antigas não são um plano de execução atual.
- G09: verificador puro, testes e documentação recuperados de `0c4733db9527060e36a94ddb1fe3146eb11f286a`. A fixture de dispositivos confiáveis já usa relógio relativo na base atual.
- G09 permanece com divergência arquitetural: 0059 atribui eventos ao tenant legado; 0061 separa auditoria global, sem demonstrar reclassificação histórica por `source_event_id`. O verificador é preparatório, não comprova migração real. Revisar contrato, classificação, anexos e imutabilidade antes de qualquer migration aditiva. Nenhum acesso remoto autorizado.
- PRs #508, #513 e #515 são as entregas consolidadas; preservar os heads históricos antes de fechar/remover referências. Não declarar como concluídos testes que ainda não foram executados.
