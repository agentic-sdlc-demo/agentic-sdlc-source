# Documentation

How the Agentic SDLC platform is built, run, deployed and configured. The specification (what the platform must
do, and why) is the OKF bundle in [spec/](../spec/index.md); these pages are the operating manual.

| Page | What it covers |
|---|---|
| [Architecture](architecture.md) | The platform's components, how a request and an unattended run flow through them, identity and trust, storage layout |
| [Local development](local-development.md) | Prerequisites, the Docker Compose stack, local configuration, tests and checks |
| [Deploying to Google Cloud](gcp-deployment.md) | Bootstrapping an environment, Terraform, images, secrets, Agent Runtime engines, configuration and rollouts |
| [Environment variables](environment-variables.md) | Every variable of every component, where it is set locally and on Google Cloud |
| [Configuration](configuration/README.md) | The `config/` folder: the access model, the lifecycle (validate, publish, activate, roll back) and common tasks |
| [Configuration reference](configuration/reference.md) | Every attribute of every configuration file, generated from `config/schemas/` |
| [Configuration samples](configuration/samples.md) | A complete, annotated set of files for one environment |
| [Implementation plan](plans/implementation-plan.md) | Phases, exit gates and what is live |

Each deployable component also has a README in its own folder, with its diagram, interfaces, variables and build
and deploy steps; the [component index](architecture.md#components) links them all.
