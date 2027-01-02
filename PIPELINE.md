# Priority Pipeline

Last updated: 2027-01-02

Maintenance note 2027-01-02: P9 volumes are now defensible: the measuring tool reports cut, fill and net separately with optional density and tonnage, terrain comparison leaves out height differences under a noise limit, and measurements can be saved with a project (`ProjectMeasurement`, `/api/projects/<id>/measurements/`).
Maintenance note 2027-01-02: P12 stakeholder reports are now branded PDF files with maps, volumes, survey changes, issues and field photos, also in the client portal and the delivery ZIP.
Maintenance note 2026-12-31: delivered features that were only reachable through the API or the command line now have dashboard and Operations controls: commercial readiness and delivery ZIP, report templates, client shares, design overlays, issue editing, 3D file checks, geometry correction, security and production checks, and demo projects.
Maintenance note 2026-07-11: P1 mobile/field photo capture passed focused API and platform-audit regressions; feature validation reconciliation now supports key-scoped updates and explicit tested-timestamp refreshes.
Maintenance note 2026-07-11: P2 AI-assisted issue detection now has a project Issues UI with source/task selection, bounded candidate previews, signed confirmation, idempotent creation, and controlled provider-failure handling.
Maintenance note 2026-10-27: P16 Gaussian splat training and viewer and P17 in-app help center are registered in the roadmap, ledger, and platform audit. A 40-image end-to-end run trained a splat with GPU OpenSplat in the worker and rendered it in the bundled viewer; retraining now survives NodeODM task cleanup and worker restarts.
Maintenance note 2026-07-12: P15 automated monitoring runs now orchestrate survey pairing, cached comparison generation, change-heatmap AI review, report snapshots, and client-portal publication through a persistent review workflow.
Maintenance note 2026-05-21: admin setting changelist controls, action bars, and paginators now use the shared shell theme tokens so they remain readable in both dark and light mode.
Maintenance note 2026-05-21: dog detection now stays on the existing GeoDeep/WebODM object-detection path, adds GSD-aware dog-size filtering, and can promote detections into reviewable project issues from the map UI.
Maintenance note 2026-05-29: deer detection and counting now use the same object-detection workflow, with class-specific GSD-aware size filtering and map counts/review issues.
Maintenance note 2026-06-01: plugin frontend builds now detect stale source files, and deer detection has a validation gate for real-world wildlife-count pilots.
Maintenance note 2026-06-18: the WebODM MCP server was updated to v1.1.0 with current dependencies, UUID task schemas, commercial/review/object-detection API coverage, and automated contract, HTTP-handler, and stdio protocol tests.
Maintenance note 2026-06-22: production AirTwin integration added a least-privilege manifest API, geospatial readiness validation, an AirTwin export preset, durable signed completion webhooks, retry tracking, and an optional shared Docker network overlay.
Maintenance note 2026-06-22: AirTwin imports now have permission-scoped acknowledgments, idempotent retry state, imported-asset timestamps, task-list visibility, and quota-cleanup protection until confirmation.
Maintenance note 2026-05-25: production deployment hardening now has a runbook, production compose overlay, environment template, and `productionreadiness` management command for commercial pilot gates.
Maintenance note 2026-05-25: commercial security review now has a runbook, DRF throttle defaults, OneDrive intake root enforcement, and `securityreview` checks for sensitive token, secret, CORS, and client-share surfaces.
Maintenance note 2026-05-27: commercial orthomosaic packages now have explicit presets and a coverage matrix for architecture/CAD construction review, agriculture field analysis, and solar panel inspection.
Maintenance note 2026-05-29: project commercial readiness now has an API checklist with package-specific system checks and manual sign-off for client delivery.
Maintenance note 2026-05-29: stakeholder reports now support architecture/CAD, agriculture, and solar templates with package-specific focus sections and caveats.
Maintenance note 2026-05-29: synthetic commercial demo projects can now be generated with `createdemoprojects` for sales, onboarding, and training.
Maintenance note 2026-05-29: feature validation reconciliation now includes commercial package records in addition to P1-P14 pipeline records.
Maintenance note 2026-05-29: client delivery bundles can now be exported as ZIP files with reports, readiness, issues, overlays/photos, and deliverable assets.
Maintenance note 2026-05-29: `COMMERCIAL_PACKAGES.md` now defines package inclusions, exclusions, quote inputs, delivery gates, and upgrade paths.
Maintenance note 2026-05-29: `COMMERCIAL_DISCLAIMERS.md` now defines standard caveats and is included in client delivery bundles.

This file is the single source of truth for the project pipeline in this fork.
It combines:

- the runtime WebODM processing foundation
- the fork's monitoring and progress workflow roadmap

When someone asks for "the pipeline", "the next item", or "what comes next", use this file.
The next item is the first stage marked `Next` in the priority roadmap.

## Current Next Item

Roadmap implementation reconciliation and QA hardening

P1 through P17 have working implementation slices. The next priority is to use the feature validation ledger, platform audit, and focused regression tests to mark which working slices are tested, untested, failing, or blocked.

## Priority Roadmap

| Priority | Stage | Type | Status | Why it matters |
| --- | --- | --- | --- | --- |
| P1 | Mobile/Field Photo Capture | Workflow | Working | Adds field context by attaching ground photos or 360 photos to map locations. |
| P2 | AI-Assisted Issue Detection | Workflow | Working | Turns imagery and change products into reviewable project issues. |
| P3 | Client Sharing Portal | Workflow | Working | Gives clients polished read-only access, comments, roles, and shareable review links. |
| P4 | Textured Model QA + Sharing | Workflow | Working | Adds textured-model readiness checks and tokenized client 3D review access. |
| P5 | Feature Validation Ledger | Platform | Working | Creates the system memory for what has been tested, what is failing, and what evidence supports maintenance decisions. |
| P6 | Core Platform Hardening | Platform | Working | Keeps custom fork features modular, testable, and easier to maintain across WebODM upgrades. |
| P7 | Monitoring Compare MVP | Workflow | Working | Protects the core progress-monitoring experience: compare orthophotos, auto-align, and generate change outputs. |
| P8 | Project Timeline Monitoring | Workflow | Working | Makes multi-date project review easier through timeline selection, compare launch, and cache invalidation. |
| P9 | DSM/DTM Delta and Cut/Fill | Workflow | Working | Extends progress review from imagery into measurable terrain and volume change products. |
| P10 | Change Issues and Annotations | Workflow | Working | Turns detected differences into traceable issues, annotations, assignments, and review outcomes. |
| P11 | Advanced Alignment | Workflow | Working | Improves comparison reliability when translation-only alignment is not enough. |
| P12 | Stakeholder Reports | Workflow | Working | Packages progress, QA, and change evidence into reports that non-technical stakeholders can review. |
| P13 | Design/BIM/Plan Overlays | Workflow | Working | Lets project teams compare reality against design, BIM, or plan references directly on the 2D map. |
| P14 | OneDrive Folder Task Intake | Workflow | Working | Streamlines repeated task creation from a configured OneDrive-synced folder. |
| P15 | Automated Monitoring Runs | Workflow | Working | Turns repeated surveys into one resumable compare, review, report, and client-publication workflow. |
| P16 | Gaussian Splat Training and Viewer | Workflow | Working | Turns completed reconstructions into photorealistic Gaussian splat scenes that teams can inspect in the browser. |
| P17 | In-App Help Center | Platform | Working | Gives users searchable, task-oriented guidance without leaving WebODM. |

## Working Product Foundation

These workflow and platform capabilities are already available and should be protected while building the next priorities.

| Priority | Stage | Type | Status | Notes |
| --- | --- | --- | --- | --- |
| P5 | Feature Validation Ledger | Platform | Working | Track feature test status, evidence, maintenance notes, status-change logs, and staff browser review for future QA. |
| P6 | Core Platform Hardening | Platform | Working | Keep core modules thin, modular, testable, and upgrade-friendly. |
| P7 | Monitoring Compare MVP | Workflow | Working | Compare orthophotos in single-task view with translational auto-alignment, overlay output, and change heatmap output. |
| P8 | Project Timeline Monitoring | Workflow | Working | Project-level timeline selection, timeline-driven compare launch, and regenerated comparison cache invalidation. |
| P9 | DSM/DTM Delta and Cut/Fill | Workflow | Working | Terrain change products beyond orthophoto-only comparison. |
| P10 | Change Issues and Annotations | Workflow | Working | Promote detected changes into trackable issues and annotations with status. |
| P11 | Advanced Alignment | Workflow | Working | Conservative rotation and scale correction when translation-only alignment confidence is weak. |
| P12 | Stakeholder Reports | Workflow | Working | Export branded PDF reports with maps, volumes, survey changes, issues and field photos; a web page and JSON are also available. |
| P13 | Design/BIM/Plan Overlays | Workflow | Working | Store project design overlays and render supported GeoJSON/Shapefile references on 2D maps. |
| P14 | OneDrive Folder Task Intake | Workflow | Working | Create import tasks from a configured OneDrive-synced folder via the `onedriveintake` management command. |
| P15 | Automated Monitoring Runs | Workflow | Working | Pair ready surveys, reuse or generate comparison products, attach AI-reviewed issues, snapshot a report, and publish through a client share. |
| P16 | Gaussian Splat Training and Viewer | Workflow | Working | Train splats with GPU OpenSplat in the worker from task OpenSfM output and open them in the bundled SuperSplat viewer. |
| P17 | In-App Help Center | Platform | Working | Searchable help topics linked from the user menu at `/help/`. |

## Runtime Processing Foundation

These are the standard WebODM processing stages. They remain the working runtime baseline, not the priority roadmap.

| Runtime Order | Stage | Type | Status | Notes |
| --- | --- | --- | --- | --- |
| 1 | Load Dataset | Runtime | Working | Ingest imagery and validate the input set. |
| 2 | Structure From Motion | Runtime | Working | Solve camera poses and sparse reconstruction. |
| 3 | Multi View Stereo | Runtime | Working | Build dense depth information. |
| 4 | Point Filtering | Runtime | Working | Clean and refine the point cloud. |
| 5 | Meshing | Runtime | Working | Generate the surface mesh. |
| 6 | Texturing | Runtime | Working | Apply imagery to 3D geometry. |
| 7 | Georeferencing | Runtime | Working | Align outputs to spatial coordinates. |
| 8 | DEM | Runtime | Working | Produce elevation products. |
| 9 | Orthophoto | Runtime | Working | Produce the orthomosaic. |
| 10 | Report | Runtime | Working | Generate the standard processing report. |
| 11 | Postprocess | Runtime | Working | Finalize assets and derived outputs. |

## Interpretation Rules

- `P1` is delivered and should remain stable.
- `P2` is delivered and should remain stable.
- `P3` is delivered as a first working portal slice and should remain stable.
- `P4` is delivered as a first textured-model QA and tokenized sharing slice and should remain stable.
- `P5` is delivered and should remain stable as the feature validation and maintenance evidence ledger.
- `P6` is delivered with an executable platform audit and should remain stable as the upgrade-safety baseline.
- `P7` is delivered with explicit monitoring compare readiness, cache state, and API regression coverage.
- `P8` is delivered with timeline readiness metadata for multi-date monitoring review.
- `P9` is delivered with DSM/DTM delta readiness metadata so terrain-product availability is visible before compare generation.
- `P10` is delivered with project issue and annotation APIs, dashboard issue controls, permissions, and regression coverage.
- `P11` is delivered with conservative similarity alignment support for low-confidence monitoring comparisons.
- `P12` is delivered with stakeholder progress report APIs, printable HTML reports, dashboard links, and regression coverage.
- `P13` is delivered with project design overlay APIs, persistent GeoJSON/Shapefile overlay rendering, permissions, and regression coverage.
- `P14` is delivered with the `onedriveintake` management command, dataset fingerprinting, duplicate protection, and regression coverage.
- `P15` is delivered with persistent monitoring runs, automatic survey pairing, resumable comparison generation, exact-pair AI review, report snapshots, and client-portal publication.
- `P16` is delivered with a GPU OpenSplat build stage, shared NodeODM task data for OpenSfM discovery, dashboard Train/View Splat controls, and the bundled SuperSplat viewer.
- `P17` is delivered with a login-protected `/help/` page, client-side topic search, and a user-menu link.
- There is no unimplemented `Next` roadmap item at the moment; use the feature validation ledger and focused regression passes to decide the next hardening or product-polish task.
- Use the feature validation ledger at `/feature-validations/` to mark completed features as `tested`, `untested`, `failing`, or `blocked` after every smoke test or regression pass.
- `Working` means the stage is available in the fork today.
- `Next` means this is the immediate next delivery target.
- `Planned` means the stage is queued after the current next item.

## Notes

- `app/static/app/js/classes/PipelineSteps.js` remains the UI-facing runtime subset only.
- `DEVELOPMENT_STATUS.md` remains the change log and implementation-status companion document.
- 2026-05-18 map review feedback pass improved project map control readability, map-type icon visibility, title contrast, and layer panel height behavior.
- 2026-05-18 shell navigation pass modernized the left menu and moved authenticated user actions to a bottom-left sidebar account card.
- 2026-05-18 backlog grooming assigned explicit P1-P14 priority order to all product and platform pipeline items.
- 2026-05-18 P5 delivered feature validation coverage metrics, attention filters, API attention fields, and staff dashboard signals for untested, failing, and blocked workflows.
- 2026-05-18 P6 delivered a platform audit service and `platformaudit` management command for upgrade-safety checks across custom docs, templates, API modules, service modules, routes, models, and settings.
- 2026-05-18 P7-P9 delivered monitoring readiness metadata for compare candidates, timeline tasks, cache state, and DSM/DTM terrain-delta availability.
- 2026-05-18 pipeline reconciliation confirmed P10-P14 already have working implementation slices and updated the roadmap table to match the codebase.
- 2026-05-20 QA hardening added `reconcilefeaturevalidations`, reconciled P1-P14 into the feature validation ledger as tested, and verified feature validation, platform audit, textured-model QA, project issue/report, and monitoring regression coverage.
- 2026-07-11 P1 QA reconciliation verified field-photo create/list/delete behavior, file and location validation, project permissions, and all 98 platform-audit surfaces. Key-scoped reconciliation refreshed only the P1 ledger timestamp after 21 focused regressions passed.
- 2026-07-11 P2 implementation added preview-and-confirm AI Review controls to the project Issues panel, bounded untrusted model output, signed exact-candidate confirmation, idempotent retry handling, and focused API/UI regression coverage.
- 2026-10-27 P16/P17 registration added the Gaussian splat plugin and help center to the feature validation ledger (23 records) and platform audit (118 surfaces), preserved OpenSfM reconstruction files with the task, recovered stale training jobs, removed the libtorch TLS bypass, and documented the NVIDIA GPU baseline.
- 2026-07-12 P15 added automated monitoring runs that connect existing timeline, comparison, AI issue, stakeholder report, and client-share capabilities behind one dashboard workflow with retry and publication state.
- 2026-05-20 UI coverage hardening added a staff Operations page so platform audit and OneDrive folder intake can be used from the browser, and the platform audit now protects that route and template.
- 2026-05-25 production hardening added `PRODUCTION_HARDENING.md`, `docker-compose.production.yml`, `.env.production.example`, and `productionreadiness` to gate commercial pilot deployments on HTTPS, stable secrets, backups, persistence, runtime health, and platform audit.
- 2026-05-25 security hardening added `SECURITY_REVIEW.md`, API throttle defaults, `securityreview`, and OneDrive intake root enforcement to gate commercial client access on sensitive-surface checks.
- 2026-05-27 commercial orthomosaic packaging added `Architecture CAD Orthomosaic`, `Agriculture Field Analysis`, and `Solar Panel Inspection` system presets plus `ORTHOMOSAIC_COMMERCIAL_FEATURES.md`.
- 2026-05-29 commercial readiness added `/api/projects/<project>/commercial/readiness` for package-specific delivery checks and project sign-off state.
- 2026-05-29 commercial report templates added `architecture_cad`, `agriculture_field`, and `solar_inspection` variants to the project progress report API.
- 2026-05-29 demo project mode added `createdemoprojects` to create architecture, agriculture, and solar sample projects with synthetic assets and ready client-delivery checks.
- 2026-05-29 commercial feature validation added ledger records for the three orthomosaic packages, commercial readiness, report templates, and demo project mode.
- 2026-05-29 delivery export added `/api/projects/<project>/delivery/export` to package project report data, readiness data, issues, and available client assets into a ZIP.
- 2026-05-29 commercial package documentation added `COMMERCIAL_PACKAGES.md` for Basic Orthomosaic, Construction Progress, Agriculture Field Analysis, and Solar Inspection offers.
- 2026-05-29 commercial disclaimers added `COMMERCIAL_DISCLAIMERS.md` and included it in delivery bundles as `commercial_disclaimers.md`.
- 2026-12-31 audit fixes ported the WebODMv2 security and reliability fixes to this fork and closed the access gaps of the Gaussian splat, geometry correction, monitoring, client share, cloud import, and OpenAerialMap endpoints; see `DEVELOPMENT_STATUS.md`.
