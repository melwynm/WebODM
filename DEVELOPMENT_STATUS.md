# Development Status

Last updated: 2026-10-30

## Purpose

This file tracks the current state of this fork so future work can start from the right baseline without having to reconstruct recent changes from commit history alone.

## Canonical Pipeline

- The single source of truth for the combined processing and roadmap pipeline now lives in `PIPELINE.md`.
- When checking what comes next, use the first stage marked `Next` in `PIPELINE.md`.

## Current Focus

- Stabilize the customized WebODM fork
- Add monitoring and progress workflows for repeated drone captures
- Reduce operational issues in local Docker and NodeODM setups

## Recently Completed

### Design Comparison for Construction (2027-01-02)

- Design overlays accept DXF drawings: the server reads them with GDAL and makes a GeoJSON for the map, with layers, colors, texts and heights. New fields `epsg`, `map_file` and `details` on `ProjectDesignOverlay` (migration 0065), new route `design-overlays/<id>/map/`
- Measuring tool: `Compare with design` gives cut, fill and net volumes of an area against a design surface, with a cut/fill map and CSV; `Elevation profile` draws DSM, DTM and design along a line
- Ellipsoidal survey heights can be converted to sea level with the bundled EGM96 geoid (`app/services/geoid.py`); the panel warns when heights seem to use different references
- Code: `app/services/design_drawings.py`, `app/services/design_surfaces.py`, `coreplugins/measure/design.py`, `coreplugins/measure/public/TerrainPanel.jsx`
- Not supported: DWG, binary DXF, MESH and 3DSOLID entities, LandXML
- Tests: `app/tests/test_design_comparison.py`, `app/static/app/js/tests/measureTerrain.test.js`

### Trustworthy Volumes and Saved Measurements (2027-01-02)

- The measuring tool no longer nets heaps against hollows: a polygon shows the volume above the base (cut), below the base (fill) and the net, instead of one number where 10 m³ above and 4 m³ below read as 6 m³ (`coreplugins/measure/volume.py`)
- A density in t/m³ gives the weight of the material above the base; it is remembered in the browser and included in the GeoJSON export
- Terrain comparison (DSM/DTM delta) leaves height differences at or under a noise limit out of the fill, cut and net volumes. The limit is 0.05 in elevation units by default, set with `WO_MONITORING_NOISE_THRESHOLD`. The unfiltered totals stay in the stats as `raw_*`, with `changed_area` and `compared_area`. The monitoring cache version is 4, so existing comparisons are generated again when opened
- Measurements can be saved with a project and are drawn on the map again at the next visit: model `ProjectMeasurement` (migration 0064), API `/api/projects/<id>/measurements/`, always stored in meters, square meters, cubic meters and tonnes
- Tests: `app/tests/test_api_project_measurements.py`, `app/static/app/js/tests/measureVolumes.test.js`

### Hidden Features Added to the Interface (2026-12-31)

- Project `Delivery` panel: commercial readiness checks and sign-off, report type, delivery ZIP, and client links (create, copy, change, turn off, delete)
- Project `Overlays` panel: upload, download, and delete design overlays; project `Issues` panel: edit and delete issues
- Task `Check files` shows the 3D model asset check; the Geometry Correction button appears on completed tasks and lists the corrected files
- Operations page: security review, production check, and demo project creation
- The delivery ZIP is streamed instead of being built in memory
- Task rows and the Operations page are readable in the dark theme

### Map Measuring Tools and Monitor Panel (2026-12-31)

- The measure plugin loads again: its stylesheet address had `?v=` after `.css`, so SystemJS ran it as a script and the ruler button was never added (`test_plugin_scripts.py`)
- The Monitor panel stays inside the map, above the Share and 3D buttons, and its labels and buttons are readable in all themes
- Geometry correction no longer fails to watch for page changes when its script loads before the page body

### Security and Reliability Fixes from the Audit (2026-12-31)

- Admin API needs a superuser; assigning projects, processing nodes, and presets checks access; login tokens in addresses (`?jwt=`) only work for reading; other websites can no longer call the API with a user's session
- Uploads stay inside the task folder, chunked uploads are assembled correctly, and HTML in task results is downloaded instead of opened
- Task locks expire, so a stopped worker no longer leaves tasks stuck; duplicated tasks no longer share a processing job or console output
- Original images of public tasks are hidden from visitors; the first administrator needs a setup code (`python manage.py setupcode`)
- Fork features: visitors of a public task can no longer start Gaussian splat training or geometry correction, publish to OpenAerialMap, start a cloud import, or reach private tasks of the same project through monitoring comparisons; client share links are only shown to people who can change the project
- No database migrations. Tests: `test_api_security.py`, `test_audit_fixes.py`, `test_fork_security.py`

### Mission Planner and Smaller Fixes (2026-12-31)

- Mission Planner's server API works (it always failed with an error for lack of a permission class). It no longer depends on when its script runs, its Save button works, its window is readable in both themes, and it shows the server's error message
- The map title is readable in all themes, and the unit menu no longer covers the opacity slider
- The secret key is kept in the media volume (`persist_secret_key.sh`), so recreating the containers does not log everybody out
- Client portal data no longer includes the email addresses of commenters
- Without `WO_ONEDRIVE_INTAKE_DIR`, only superusers can use the OneDrive intake form

### Smoke Test Fixes (2027-01-01)

- The Share window opens again: all bundles use one copy of React (`webpack.config.js`), because its QR code needs hooks
- Monitoring comparisons send their bounds as longitude and latitude, so the map shows them instead of jumping away
- Design overlays and field photos are served through `design-overlays/<id>/download/` and `field-photos/<id>/download/` with project permissions; broken overlay files are refused on upload
- Fixed the full-screen icon, map marker images, the Contours and object detection labels in the dark theme, and the Monitor panel on phones
- The map of a single task loads and saves the design overlays and field photos of its project, as the project map did
- Comparison tiles too small to see are sent empty: at low zoom levels one tile took from 20 seconds to minutes of CPU time
- The Share window is readable in the dark theme
- The result of a measurement (area, length, volume) is visible: its popup was 2 pixels wide
- Plugin scripts have a version in their address and are checked by the browser before use. Browsers kept the previous `main.js` after an update, which hid the measuring tool
- Opening the Share window no longer makes a task or project public by itself: the owner ticks Enabled
- Plant Health works for orthophotos without an alpha band (the band count was one too low and the map showed Internal Server Error), and orthophotos with red, green, blue and nir but no alpha show their edge tiles
- Measurement points can be selected, moved and deleted, while drawing (click a point, then drag it, click the map or press Delete) and afterwards (Edit points in the result); length, area and volume follow (`coreplugins/measure/public/editing.js`)
- While drawing an area, the first point turns green with "Click to close the shape" when the pointer is on it, the closing side is shown, and a click there finishes the measurement
- Each side of a measurement has a blue dot in its middle: dragging or clicking it adds a point there. A double click on a point removes it (on empty map it still finishes the measurement)
- Larger text for the measurement results and the measuring panel
- The Contours, object detection and measuring panels open at the top of the map, so they fit on small screens

### Local Image Rebuild (2026-10-30)

- Rebuilt `webodm_webapp_local` from commit `75565645` and recreated `webapp` and `worker`; the previous image is tagged `webodm_webapp_local:pre-2026-10-30` for rollback
- First full build of the OpenSplat stage since removing `--no-check-certificate`: the 2.5 GB libtorch archive downloaded over verified HTTPS, OpenSplat 1.1.5 (commit `4eb1c5e`) compiled, and the image check found no missing libraries
- Verified container code matches the commit, the worker sees the RTX 4070 and runs OpenSplat, Celery is online, migrations are current, the platform audit reports 118/118, 66 focused tests pass (boundaries, monitoring runs, Gaussian splat, presets, feature validation, platform audit, help, AI issues, thermal ortho), and the dashboard bundle, help script, and splat plugin assets are served


### Gaussian Splat Source Preset Memory Fix

- The preset requested an ultra dense point cloud, octree depth 12, and a 2M-face 3D mesh, which ran out of memory in meshing on a ~15 GB host with only 40 images. OpenSplat trains from the sparse OpenSfM reconstruction and photos, so the preset now keeps ultra feature extraction, FLANN matching with 8 neighbors, triangulation SfM, and 30,000 minimum features, and leaves dense point cloud and mesh settings at WebODM defaults
- The 486-image splat from 2026-08-30 had been processed with custom low-quality options, not this preset; the preset had never completed on this host before the change
- Verified: a 120-image task with the updated preset completed in about 18 minutes with NodeODM peaking at 11.1 GiB of 15.25 GiB, then trained a 225 MB splat with CUDA OpenSplat in about 5 minutes that renders cleanly in the bundled viewer
- Added a regression test that keeps dense and mesh overrides out of the preset; corrected the user manual, which said tasks from other presets could not be trained


### Monitoring Run Module Boundary Fix

- `app/services/monitoring_runs.py` no longer imports `worker.tasks`; the monitoring-run API passes `enqueue_monitoring_compare` into `create_monitoring_run` and `retry_monitoring_run`, keeping services independent of Celery as `MODULE_BOUNDARIES.md` requires
- `test_module_boundaries.test_services_do_not_import_worker_layer` passes again (it had failed since commit `bc18b026`); 34 boundary, monitoring-run, platform-audit, and feature-validation tests pass and the platform audit reports 118/118
- Refreshed the P6 and P15 feature-validation records after this pass


### P16 Gaussian Splat and P17 Help Center Registration

- Registered Gaussian splat training/viewer (P16) and the in-app help center (P17) in `PIPELINE.md`, the feature validation ledger (now 23 records), and the platform audit (now 118 surfaces, including the `/help/` route and bundled viewer license)
- Training now copies `reconstruction.json`, `camera_models.json`, and `reference_lla.json` into the task's `assets/opensfm` and replaces dangling input links, so retraining works after NodeODM's 48-hour task cleanup
- A pending or running training job whose status has not changed for 15 minutes (`GAUSSIAN_SPLAT_STALE_JOB_SECONDS`) can be queued again; previously a worker restart left the task permanently stuck as running
- Removed `--no-check-certificate` from the libtorch download; the URL validates over TLS in the CUDA build image
- Kept the NVIDIA GPU stack as this fork's compose baseline and documented the host requirement in `PRODUCTION_HARDENING.md`; added Gaussian splat steps to `USER_MANUAL.md`
- End-to-end check: processed 40 images from project 14 with the Gaussian Splat Source preset (project 17), trained 7,000 iterations with CUDA OpenSplat in about 5 minutes (162 MB PLY), confirmed owner-only download, and rendered the splat in the bundled viewer
- The preset ran out of memory in Poisson meshing (octree depth 12, 2M faces) on this ~15 GB WSL host even with 40 images; the run completed after restarting from meshing at octree depth 11 and 1M faces. Splat training does not use the mesh

### Application Hardening Follow-up

- Repaired the production frontend command and verified the exact package script completes successfully
- Lazy-loaded the project issue panel and map histogram, moved the D3-backed chart out of the initial map bundle, and added stable content-hashed lazy chunks
- Removed duplicate static discovery and gave embedded-admin styles unique asset names; `collectstatic --dry-run` now completes without duplicate-path warnings
- Added a 500-survey monitoring regression and removed per-task project lookups; the large timeline now uses one task query and six total request queries
- Improved phone and tablet layouts, accessible names, busy states, active-step semantics, and loading/error announcements across issue, AI review, and monitoring panels
- Passed 41 focused regressions for P1, P4, P5, P13, P14, and the commercial feature set, then refreshed those 11 ledger entries; all 21 canonical records are tested

### Integrated QA Hardening and Local Release

- Hardened monitoring-run dispatch, retry, concurrency, and worker result ownership so late jobs cannot replace newer or published state
- Prevented stale monitoring and AI review responses, serialized issue status updates, enforced read-only controls, and improved accessible control state
- Added server-side client comment validation with preserved drafts and field-specific feedback
- Passed 47 integrated backend tests, 15 focused frontend tests, migration consistency checks, and all 108 platform-audit checks; details are recorded in `QA_VERIFICATION_2026-09-06.md`
- Refreshed only the exercised P2, P3, P6, P7-P12, and P15 feature-validation records as tested; other validation timestamps were left unchanged
- Rebuilt the shared local web/worker image, collected current static assets, applied it to both services, and verified WebODM 2.9.2, the public status endpoint, current migrations, worker startup, and served Dashboard bundles

### P15 Automated Monitoring Runs

- Added persistent project monitoring runs with automatic newest-versus-previous survey selection, duplicate active-run protection, comparison job tracking, failure state, and retry
- Added a project dashboard Monitoring panel for survey selection, comparison progress, map/report access, exact-pair AI review, issue confirmation, run history, and publication
- Extended AI review to inspect generated change heatmaps and bind signed candidate confirmation to the exact monitoring run, current task, and baseline task
- Added immutable report snapshots at publication and automatic reuse or creation of an active read-only client share
- Added published monitoring reviews and token-scoped report access to the client portal
- Added focused backend and frontend regression coverage, migration checks, production bundle verification, and platform-audit protection

### P2 AI Review Workflow

- Added an editor-only AI Review panel to project Issues with field-photo, task, orthophoto, and image-count controls
- Added preview-first candidate review and 15-minute signed confirmation so issue creation uses the exact preview without a second model call
- Bounded model-generated candidates and text, normalized confidence and classifications, and converted malformed responses and provider timeouts into controlled errors
- Made signed confirmation idempotent so retries cannot duplicate project issues, and stored model, response, and confirmation metadata on created issues
- Passed 31 focused backend regressions, five frontend tests, and the complete frontend build

### P1 QA Reconciliation

- Verified mobile/field photo create, list, delete, file validation, location validation, and project permission behavior
- Added key-scoped feature validation reconciliation so focused QA can update one or more selected ledger records without changing unrelated features
- Added an explicit tested-timestamp refresh option and regression coverage for targeted updates and invalid refresh requests
- Passed 21 focused feature validation, field photo, and platform audit tests; the executable platform audit also passed all 98 protected surfaces
- Refreshed only the live P1 ledger record after the successful pass

### MCP Server Synchronization

- Updated the WebODM MCP server to v1.1.0 with `@modelcontextprotocol/sdk` 1.29.0 and `form-data` 4.0.6
- Added MCP tools for commercial readiness, delivery exports, progress reports, AI issue detection, feature validation, project issues, evidence uploads, client shares, monitoring timeline, 3D QA, and object detection including deer
- Corrected task ID schemas to use WebODM UUID strings
- Added non-interactive contract tests, mock WebODM HTTP handler tests, and an MCP stdio client/server handshake test
- Updated MCP API mapping, examples, quickstart, maintenance, and connection-test guidance

### Commercial Disclaimers

- Added `COMMERCIAL_DISCLAIMERS.md` with standard caveats for drone outputs, data quality, measurements, construction, agriculture, solar, thermal, AI/object detection, monitoring, client sharing, and open-source licensing
- Included the disclaimer document in client delivery ZIP bundles as `commercial_disclaimers.md`
- Updated the user manual, package guide, orthomosaic feature matrix, pipeline notes, delivery export tests, and platform audit protection

### Commercial Package Documentation

- Added `COMMERCIAL_PACKAGES.md` as the internal package/pricing reference for Basic Orthomosaic, Construction Progress, Agriculture Field Analysis, and Solar Inspection
- Documented inclusions, exclusions, required delivery gates, quote inputs, standard quote language, upgrade paths, and delivery checklist
- Updated the user manual, orthomosaic feature matrix, pipeline notes, and platform audit to protect the commercial package reference

### Client Delivery Export Bundle

- Added `/api/projects/<project>/delivery/export` to produce ZIP handoff bundles for client delivery
- Added manifest, progress report JSON, commercial readiness JSON, issues JSON, and available task assets such as orthophoto, DSM, DTM, thermal orthophoto, report PDF, design overlays, and field photos
- Added regression coverage for bundle contents, selected report templates, project-scoped permissions, and platform audit protection
- Updated the user manual, orthomosaic commercial feature matrix, and pipeline notes with the delivery export workflow

### Commercial Feature Validation Records

- Extended feature validation reconciliation to include commercial package records alongside the P1-P14 pipeline records
- Added commercial ledger entries for architecture/CAD orthomosaic, agriculture field analysis, solar panel inspection, commercial readiness checklist, report templates, and demo project mode
- Updated reconciliation output/help text and regression coverage for the expanded ledger
- Updated the user manual and pipeline notes so commercial validation records are part of the operating process

### Commercial Demo Project Mode

- Added `createdemoprojects` to generate synthetic architecture/CAD, agriculture, and solar demo projects for sales, onboarding, and training
- Added synthetic raster deliverables, package-specific commercial readiness sign-off, expiring reviewer shares, design/field evidence, and resolved sample issues
- Added regression coverage to confirm demo projects are ready and command reruns do not duplicate project records
- Updated the user manual, orthomosaic commercial feature matrix, pipeline notes, and platform audit to protect demo generation

### Customer-Specific Report Templates

- Added commercial project report templates for architecture/CAD construction review, agriculture field analysis, and solar panel inspection
- Extended `/api/projects/<project>/reports/progress` with a `template` query parameter and automatic fallback to the project's selected commercial readiness package
- Added report focus sections, evidence counters, and package-specific commercial caveats to printable HTML reports
- Added regression coverage for template selection, package fallback, JSON output, HTML output, and project-scoped permissions

### Project Commercial Readiness Checklist

- Added project-level commercial readiness records for selected package, manual sign-off flags, reviewer notes, updater, and timestamps
- Added `/api/projects/<project>/commercial/readiness` to combine package-specific system checks with manual sign-off for client delivery
- Added readiness checks for orthomosaic deliverables, processing completion, failed tasks, required DSM/DTM assets, design overlays, expiring client shares, stakeholder reports, and open issues
- Added regression coverage for architecture/CAD readiness, blocked solar readiness, and project-scoped permissions
- Updated the user manual, orthomosaic commercial feature matrix, pipeline notes, and platform audit to protect the checklist

### Commercial Orthomosaic Package

- Added customer-specific system presets for `Architecture CAD Orthomosaic`, `Agriculture Field Analysis`, and `Solar Panel Inspection`
- Added `ORTHOMOSAIC_COMMERCIAL_FEATURES.md` as the commercial coverage matrix for orthomosaic features across architecture/CAD construction review, agriculture field analysis, and solar panel inspection
- Updated the user manual and platform audit so the orthomosaic package remains visible and protected during upgrades
- Added preset regression coverage so the commercial presets remain available through the API and keep their key delivery options

### User Manual

- Added `USER_MANUAL.md` as an operator and pilot-customer manual covering projects, processing, map review, field photos, design overlays, issues, AI-assisted review, object detection, monitoring, client sharing, Operations, readiness checks, troubleshooting, and commercial-use safeguards
- Updated the platform audit so the user manual remains protected during upgrades

### Production Deployment Hardening

- Added `PRODUCTION_HARDENING.md` as the commercial pilot deployment runbook for HTTPS, persistent storage, backups, restore drills, health checks, monitoring, and launch gates
- Added `docker-compose.production.yml` with health checks and JSON log rotation defaults for webapp, worker, db, broker, and NodeODM
- Added `.env.production.example` with required production environment variables and durable storage paths
- Added `productionreadiness` to check risky deployment settings, stable secrets, HTTPS cookie posture, backups, persistence, runtime DB/media/migration state, platform audit, feature validation ledger, and processing nodes
- Added regression coverage for production readiness checks and command JSON output
- Updated the platform audit so production hardening files and commands remain protected during upgrades

### Commercial Security Review

- Added `SECURITY_REVIEW.md` as the commercial security gate for deployment configuration, API throttling, client-share links, OneDrive intake paths, OpenAI key handling, and token hygiene
- Added default DRF anonymous and authenticated API throttles configurable through `WO_API_ANON_THROTTLE_RATE` and `WO_API_USER_THROTTLE_RATE`
- Added `securityreview` to check risky settings, throttling, client-share token shape, API token entropy, frontend OpenAI key exposure, OneDrive intake root policy, share expiry, expired enabled shares, stored API token shape, and default test accounts
- Added OneDrive intake root enforcement when `WO_ONEDRIVE_INTAKE_DIR` is configured
- Added regression coverage for security review checks and OneDrive path restriction
- Updated the platform audit so security review files and commands remain protected during upgrades

### Feature Validation QA Reconciliation

- Added `reconcilefeaturevalidations` to create or update P1-P14 feature validation records from the canonical pipeline
- Reconciled the local feature validation ledger so all P1-P14 records exist, are marked tested, and have maintenance notes tied to regression evidence
- Added regression coverage for the reconciliation command, including preservation of manual notes by default
- Verified feature validation, platform audit, textured-model QA, project issue/report, and monitoring regression suites

### UI Coverage Hardening

- Added a staff Operations page at `/operations/` under Administration so operational features are available from the browser
- Exposed platform audit results with OK/missing/error counts and detailed protected surfaces
- Exposed OneDrive folder intake with project selection, folder path, minimum age, dry-run, and no-process controls
- Added regression coverage for staff access, regular-user blocking, and dry-run intake from the UI
- Updated the platform audit to protect the Operations route and template

### Monitoring Readiness UX

- Added readiness indicators to the monitoring timeline panel so users can see reference readiness, comparison readiness, DSM/DTM delta availability, and cache state before loading a comparison
- Added asset badges to timeline tasks for orthophoto, DSM, and DTM availability
- Added React regression coverage for the monitoring readiness panel

### Feature Validation Dashboard UX

- Reworked the staff feature validation page into a system-health dashboard grouped by P1-P14 pipeline item
- Added top-level health metrics for test coverage, attention items, tested records, and tracked features
- Added per-pipeline coverage cards with status counts, evidence links, maintenance notes, and inline editing
- Added an attention panel so untested, failing, and blocked features are visible without scanning the full list

### Pipeline Reconciliation

- Rechecked P1 through P14 against implementation evidence in APIs, services, models, management commands, UI hooks, and regression tests
- Confirmed P10 through P14 already have working implementation slices and updated the canonical pipeline to match the codebase
- Reframed the next priority as QA and hardening through the feature validation ledger instead of another unimplemented roadmap item

### Monitoring Compare, Timeline, And Terrain Readiness

- Added a monitoring readiness service that reports whether tasks can be compared, which source assets are present, which DSM/DTM terrain delta products are possible, and whether a comparison cache is ready
- Added readiness metadata to monitoring timeline, candidates, and compare API responses
- Extended monitoring regression coverage for readiness metadata, terrain-delta availability, and cache readiness after product generation
- Updated the platform audit to protect the monitoring readiness service
- Updated the canonical pipeline so P7, P8, and P9 are working and P10 is the next priority

### Core Platform Hardening - Platform Audit

- Added a platform audit service that verifies custom fork docs, templates, API modules, service modules, routes, models, and settings still exist after upgrades or refactors
- Added a `platformaudit` management command that reports missing or broken custom surfaces and exits non-zero when required pieces are absent
- Added regression coverage for the audit service, JSON command output, command summary output, and missing-file reporting
- Updated the canonical pipeline so P6 is working and P7 is the next priority

### Textured Model QA And Sharing

- Added a textured-model QA service that reports model, GLB, point cloud, camera-shot, and 3D tile asset readiness
- Added project task QA API at `/api/projects/<project>/tasks/<task>/3d/qa`
- Added tokenized client 3D review pages from client share links without requiring the task or project to be public
- Added client-share asset, safe textured model, scene, and QA API routes for read-only 3D model access
- Added client portal links to open 3D review when model or point-cloud assets are available
- Added regression coverage for QA status, project permissions, tokenized 3D page rendering, and client-share model asset access

### Feature Validation Ledger

- Added a feature validation ledger for tracking whether features are untested, testing, tested, failing, or blocked
- Added admin and staff-only API access for feature validation records with area, evidence URL, test notes, and maintenance notes
- Added a staff browser page at `/feature-validations/` for reviewing and updating feature validation records from the WebODM UI
- Added automatic tester/time stamping when a feature is marked tested
- Added structured `app.logger` entries when feature validation records are created or their status changes
- Added regression coverage for admin-only access, tested stamping, area/status filters, status-change logging, and browser-page updates

### Client Sharing Portal

- Added project-scoped client share links with viewer and reviewer roles
- Added tokenized client portal access without requiring a WebODM user account or making the whole project public
- Added reviewer-only client comments with optional project task, issue, and GeoJSON geometry association
- Added portal JSON and comment APIs for integration with richer client review screens
- Added a lightweight client portal page that summarizes deliverables, open review items, access role, and comments
- Added regression coverage for share management permissions, anonymous portal access, reviewer comments, read-only viewer behavior, expired/disabled links, and portal rendering

### AI-Assisted Issue Detection

- Added server-side OpenAI API key and model settings under the singleton application Settings record
- Added a backend AI issue detection service that prepares safe image previews from field photos or orthophoto previews
- Added a project AI issue detection API that calls OpenAI from the server and creates reviewable `in_review` project issues
- Preserved the human-review loop by storing AI-created issues as normal project issues with AI metadata and confidence
- Added regression coverage for OpenAI request wiring, missing API key handling, issue creation, and project permissions

### Mobile/Field Photo Capture

- Added project-scoped field photo records for ground photos and 360 photos with GeoJSON point locations
- Added upload, list, update, and delete API support with project permission checks and optional task association
- Added map markers and photo popups for field photos in the 2D map
- Added a map camera control so project editors can attach a field photo to a clicked map location
- Added regression coverage for create/list/delete, file validation, location validation, and project permissions

### Design/BIM/Plan Overlays

- Added project-scoped design overlay records with upload, list, and delete API support
- Added permission checks so project viewers can load overlays and project editors can manage them
- Render supported GeoJSON and zipped Shapefile overlays automatically in the 2D map layer control
- Reused the existing map overlay parser path so temporary and persistent overlays stay consistent
- Added regression coverage for overlay create/list/delete, file validation, and project permissions

### Object Detection Stability

- Fixed object detection worker failures caused by serialized worker execution not having access to module-level imports
- Added regression coverage for object detection code paths
- Added ONNX compatibility handling for newer custom models, including the dog model case that required opset down-conversion for the runtime in this stack
- Added GSD-aware dog-size filtering for custom dog detections so implausibly small or large generic-model detections are removed before GeoJSON output
- Added deer detection and counting through the object detection workflow, using the generic custom model path with deer-specific GSD-aware size filtering
- Added `DEER_DETECTION_VALIDATION.md` to separate technical readiness from commercial wildlife-count validation on real imagery
- Added an object detection map action to promote current detections into reviewable project issues, preserving human confirmation before reporting or population counts

### Plugin Build Reproducibility

- Updated plugin build checks so stale frontend source files trigger a rebuild even when `public/build` already exists
- Fixed generated plugin webpack config path resolution so plugin builds do not depend on the current shell directory
- Added regression coverage for plugin stale-build detection

### Monitoring And Progress MVP

- Added a first monitoring compare workflow for orthophotos in single-task map view
- Added a `Monitor` UI control to compare the current task with another completed task in the same project
- Implemented automatic alignment correction before overlay generation to compensate for small georeferencing drift from non-RTK flights
- Generated two outputs for review:
  - aligned comparison overlay
  - change heatmap overlay
- Added backend caching for generated monitoring products
- Added regression tests for alignment estimation and monitoring tile/API generation

### Project Timeline Monitoring

- Expanded monitoring from a single-task compare flow into a project-level timeline workspace
- Added a project monitoring timeline API that lists completed orthophoto tasks in timeline order
- Added timeline-driven reference and compare task selection in the map UI
- Added direct comparison launch from timeline-selected tasks instead of only from the current task context
- Added monitoring cache invalidation when orthophoto inputs change and when compared tasks are deleted
- Added regression coverage for timeline ordering and cache invalidation behavior

### DSM/DTM Delta And Cut/Fill

- Added optional DSM and DTM delta products to monitoring comparisons when both selected tasks have matching DEM assets
- Generated terrain delta tile overlays alongside the existing aligned orthophoto and change heatmap layers
- Added cut/fill-style volume summaries, net volume, delta range, and valid-pixel stats to terrain layers
- Extended monitoring cache invalidation to include DSM and DTM input timestamps
- Added regression coverage for terrain layer generation, tile serving, and orthophoto-only fallback behavior

### OneDrive Folder Task Intake

- Added a `onedriveintake` management command for creating WebODM import tasks from a OneDrive-synced local folder
- Supports zipped datasets and immediate child folders containing imagery
- Packages folder datasets into WebODM's existing `media/imports` flow and queues them with `pending_action=IMPORT`
- Tracks processed dataset fingerprints in a cache state file to avoid duplicate task creation on repeated runs
- Supports `WO_ONEDRIVE_INTAKE_DIR`, `--folder`, `--min-age`, `--dry-run`, and `--no-process`

### Change Issues And Annotations

- Added project-level issue and annotation tracking for detected changes, defects, progress notes, and review annotations
- Added nested project issue API endpoints with project-level permission checks and GeoJSON geometry validation
- Added a dashboard issues panel for creating issues, listing current issues, and updating issue status
- Added Django admin management and regression coverage for create/list/update, project permission enforcement, task ownership validation, and geometry validation

### Stakeholder Progress Reports

- Added a project progress report API for dashboard/client reporting
- Added printable stakeholder web reports with a `Print / Save PDF` action
- Reports summarize project metadata, task counts, latest deliverables, exported assets, and open issues/annotations
- Added a dashboard `Report` link for each project
- Added regression coverage for JSON reports, printable HTML, and project-scoped permissions

### Advanced Alignment

- Added similarity alignment metadata for monitoring comparisons, including transform type, rotation, scale, center point, and translation
- Added a conservative rotation/scale search path that runs only when the existing translation alignment has low confidence
- Updated aligned overlay transform and overlap bounds calculations to support similarity transforms instead of translation-only shifts
- Reduced alignment preview size to keep monitoring comparisons responsive while preserving full-resolution output generation
- Added regression coverage for translation stability and similarity-transform application

### Core Platform Hardening

- Added `ARCHITECTURE.md` and `MODULE_BOUNDARIES.md` to define core layer responsibilities, service boundaries, import direction, and upgrade-confidence rules
- Added `app/services/` as the application service layer
- Moved project progress report construction and HTML rendering from the API view into `app/services/project_reports.py`
- Added `ProjectPermissionPolicy` as a central project-scoped API permission entry point
- Updated newer project-scoped APIs to use the permission policy instead of duplicating direct project access checks
- Split monitoring implementation into focused services for alignment, cache, overlays, payloads, and product orchestration
- Removed the legacy `app/monitoring.py` compatibility facade and moved runtime callers to service imports
- Replaced the test-named async result abstraction with `worker/results.py` so runtime APIs and plugins do not import test plumbing

### Default NodeODM Repair

- Added a `syncdefaultnodes` management command to repair legacy default-node aliases such as `nodeodm`
- Reassigns tasks from stale default-node records to the current default node hostname
- Wired the command into startup so the stack can self-heal when default node aliases drift
- Added a regression test covering the legacy `nodeodm` hostname repair path

### Mission Planner Alias Cleanup

- Stopped startup warnings caused by the legacy `mission-planner` alias folder being discovered alongside the canonical `mission_planner` package
- Plugin discovery now prefers canonical underscore-named packages when a hyphenated legacy alias exists next to them
- Added regression coverage so hyphenated legacy aliases are skipped when a valid underscore twin is present

## What Is Working Now

- Standard WebODM task processing
- Default local WebODM UI on port `8000`
- Object detection, including the previously failing dog model path
- Monitoring compare for orthophotos with automatic translational alignment correction
- Monitoring readiness metadata for compare eligibility, cache state, and DSM/DTM terrain-delta availability
- Monitoring alignment can now carry rotation and scale corrections when translation-only confidence is weak
- Monitoring compare from a project timeline view with timeline-based task selection
- DSM/DTM terrain delta overlays and cut/fill-style volume stats when compared tasks include DEM assets
- Project issues and annotations from the dashboard via each project's `Issues` panel
- Project field photos from the 2D map via the camera control and field-photo marker layer
- AI-assisted issue detection via server-side OpenAI configuration and the project issue review workflow
- Client sharing portal links with viewer/reviewer roles and tokenized client comments
- Textured model QA and tokenized client 3D review links
- Feature validation ledger via `/feature-validations/`, `/api/feature-validations/`, and Django admin for tested/untested/failing/blocked tracking
- Platform upgrade audit via `python manage.py platformaudit`
- Production readiness gate via `python manage.py productionreadiness`
- Security review gate via `python manage.py securityreview`
- Stakeholder progress reports from the dashboard via each project's `Report` link
- OneDrive-synced folder task intake via `python manage.py onedriveintake --project <id> --folder <path>`
- NodeODM stale-hostname repair via `python manage.py syncdefaultnodes --count 1`

## Known Limits

### Monitoring

- Monitoring still uses orthophoto-to-orthophoto comparison as the required alignment baseline
- DSM/DTM terrain products are available only when both compared tasks have matching DEM assets
- Advanced alignment is a conservative similarity transform; it is not full local/rubber-sheet warping yet
- No rubber-sheet/local warping or design/BIM comparison workflow yet

### Operations

- There is an unrelated local deletion at `nodeodm/external/NodeODM` that has intentionally been left untouched
- If a stale default processing node ever persists after a restart, you can repair it manually with `docker exec webapp python manage.py syncdefaultnodes --count 1`


## Useful Commands

```bash
docker compose build webapp
docker-compose up -d webapp worker
docker exec webapp python manage.py test app.tests.test_monitoring --keepdb
docker exec webapp python manage.py test app.tests.test_api_project_issues --keepdb
docker exec webapp python manage.py test app.tests.test_api_project_reports --keepdb
docker exec webapp python manage.py test app.tests.test_api_client_portal --keepdb
docker exec webapp python manage.py test app.tests.test_api_textured_model_qa --keepdb
docker exec webapp python manage.py test app.tests.test_api_feature_validation --keepdb
docker exec webapp python manage.py test app.tests.test_platform_audit --keepdb
docker exec webapp python manage.py test app.tests.test_production_readiness --keepdb
docker exec webapp python manage.py test app.tests.test_security_review --keepdb
docker exec webapp python manage.py test app.tests.test_onedrive_intake --keepdb
docker exec webapp python manage.py test app.tests.test_app.TestApp.test_syncdefaultnodes_repairs_legacy_default_node --keepdb
docker exec webapp python manage.py platformaudit
docker exec webapp python manage.py productionreadiness
docker exec webapp python manage.py securityreview
docker exec webapp python manage.py syncdefaultnodes --count 1
docker exec webapp python manage.py onedriveintake --project <project-id> --folder /webodm/app/media/imports/onedrive --dry-run
```
