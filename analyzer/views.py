import logging
import os
import shutil
import tempfile

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, redirect, render

from codegraph.rate_limit import check_rate_limit, rate_limited_response

from .models import Scan
from .services.archive_handler import extract_archive, find_effective_root
from .services.code_scanner import ScanTimeoutError, scan_project
from .services.github_errors import GitHubImportError, NoPythonFilesError
from .services.github_import import import_github_repository


logger = logging.getLogger(__name__)
SAMPLE_PROJECT_DIR = os.path.join(settings.BASE_DIR, 'sample_project')
HISTORY_PAGE_SIZE = 20
MAX_SCAN_FIELD_LENGTH = 255


def _landing_schema():
    site_url = (getattr(settings, 'SITE_URL', '') or '').rstrip('/')
    return {
        '@context': 'https://schema.org',
        '@type': 'WebApplication',
        'name': getattr(settings, 'SITE_NAME', 'CodeGraph'),
        'url': f'{site_url}/',
        'description': getattr(settings, 'SITE_DESCRIPTION', ''),
        'applicationCategory': 'DeveloperApplication',
        'operatingSystem': 'Any (web browser)',
        'browserRequirements': 'JavaScript enabled for the interactive graph view',
    }


def landing(request):
    return render(
        request,
        'analyzer/landing.html',
        {'landing_schema': _landing_schema()},
    )


def _truncate_field(value, limit=MAX_SCAN_FIELD_LENGTH):
    value = str(value or '')
    return value[:limit]


def _check_limit(request, scope, identifier=''):
    allowed, retry_after = check_rate_limit(
        request, scope, identifier=identifier
    )
    if not allowed:
        return rate_limited_response(request, retry_after)
    return None


@login_required
def index(request):
    scans = Scan.objects.filter(user=request.user)

    aggregate = scans.aggregate(
        total_projects=Count('id'),
        total_files=Sum('total_files'),
        total_nodes=Sum('total_nodes'),
        total_dead_code=Sum('dead_code_count'),
        total_cycles=Sum('cycle_count'),
    )
    stats = {key: value or 0 for key, value in aggregate.items()}

    recent_scans = scans.only(
        'id',
        'name',
        'source_label',
        'created_at',
        'total_files',
        'total_nodes',
        'dead_code_count',
        'cycle_count',
    )[:8]

    return render(
        request,
        'analyzer/index.html',
        {
            'recent_scans': recent_scans,
            'stats': stats,
        },
    )


def _format_upload_limit(num_bytes):
    if num_bytes >= 1024 * 1024 and num_bytes % (1024 * 1024) == 0:
        return f'{num_bytes // (1024 * 1024)} MB'
    if num_bytes >= 1024 and num_bytes % 1024 == 0:
        return f'{num_bytes // 1024} KB'
    return f'{num_bytes} byte' if num_bytes == 1 else f'{num_bytes} bytes'


def _upload_name_parts(uploaded):
    """Return a safe display label and scan title from the upload name."""
    raw_name = getattr(uploaded, 'name', '') or 'upload.zip'
    # Browsers may send a path-like filename; keep only the final component.
    clean_name = raw_name.replace('\\', '/').rsplit('/', 1)[-1].strip()
    if not clean_name:
        clean_name = 'upload.zip'
    if not clean_name.lower().endswith('.zip'):
        clean_name = f'{clean_name}.zip'
    display_label = _truncate_field(clean_name)
    scan_name = _truncate_field(clean_name[:-4].strip()) or 'Uploaded Project'
    return display_label, scan_name


@login_required
def analyze(request):

    if request.method != 'POST':
        return redirect('analyzer:analysis')

    limited = _check_limit(request, 'analyze', identifier=str(request.user.pk))
    if limited is not None:
        return limited

    source = request.POST.get('source')
    tmp_dir = None

    try:

        if source == 'sample':

            root_path = SAMPLE_PROJECT_DIR
            label = 'sample_project'
            name = 'Sample Django Project'

        elif source == 'upload':

            uploaded = request.FILES.get('project_zip')

            if not uploaded:
                messages.error(
                    request,
                    'Please choose a .zip file to upload.'
                )
                return redirect('analyzer:analysis')

            if not uploaded.name.lower().endswith('.zip'):
                messages.error(
                    request,
                    'Only .zip files are supported.'
                )
                return redirect('analyzer:analysis')

            max_upload_bytes = int(settings.UPLOAD_MAX_ARCHIVE_BYTES)
            uploaded_size = getattr(uploaded, 'size', 0) or 0
            if uploaded_size > max_upload_bytes:
                messages.error(
                    request,
                    'That zip file is too large to upload. The maximum size is '
                    f'{_format_upload_limit(max_upload_bytes)}.'
                )
                return redirect('analyzer:analysis')

            tmp_dir = tempfile.mkdtemp(
                prefix='codegraph_'
            )

            zip_path = os.path.join(
                tmp_dir,
                'upload.zip'
            )

            written = 0
            exceeded = False
            with open(zip_path, 'wb') as f:
                for chunk in uploaded.chunks():
                    written += len(chunk)
                    if written > max_upload_bytes:
                        exceeded = True
                        break
                    f.write(chunk)

            if exceeded:
                # Never trust the declared upload size alone; enforce the
                # limit on actual streamed bytes as well.
                messages.error(
                    request,
                    'That zip file is too large to upload. The maximum size is '
                    f'{_format_upload_limit(max_upload_bytes)}.'
                )
                return redirect('analyzer:analysis')

            extract_dir = os.path.join(
                tmp_dir,
                'extracted'
            )

            os.makedirs(
                extract_dir,
                exist_ok=True
            )

            try:
                extraction = extract_archive(
                    zip_path,
                    extract_dir
                )
            except NoPythonFilesError:
                messages.error(
                    request,
                    'No .py files were found in that project — '
                    'check the zip contains your source code, not just assets.'
                )
                return redirect('analyzer:analysis')
            except GitHubImportError as exc:
                messages.error(
                    request,
                    exc.user_message
                )
                return redirect('analyzer:analysis')

            root_path = find_effective_root(
                extraction.extract_dir
            )

            label, name = _upload_name_parts(uploaded)

        else:

            messages.error(
                request,
                'Unknown analysis source.'
            )

            return redirect('analyzer:analysis')

        has_py_files = any(
            f.endswith('.py')
            for _, _, files in os.walk(root_path)
            for f in files
        )

        if not has_py_files:

            messages.error(
                request,
                'No .py files were found in that project — '
                'check the zip contains your source code, not just assets.'
            )

            return redirect('analyzer:analysis')

        try:

            result = scan_project(root_path)

        except ScanTimeoutError:
            logger.warning(
                'Project scan exceeded the time limit.',
                extra={
                    'user_id': request.user.pk,
                    'event': 'scan.timeout',
                },
            )
            messages.error(
                request,
                'That project took too long to analyze and exceeded the time '
                'limit. Try a smaller repository.'
            )
            return redirect('analyzer:analysis')
        except Exception:

            logger.exception('Unexpected error while scanning a project.')
            messages.error(
                request,
                'Something went wrong while analyzing that project. Try again.'
            )
            return redirect('analyzer:analysis')

        stats = result['stats']

        scan = Scan.objects.create(
            user=request.user,
            name=_truncate_field(name),
            source_label=_truncate_field(label),
            total_files=stats['total_files'],
            total_nodes=stats['total_nodes'],
            total_edges=stats['total_edges'],
            dead_code_count=stats['dead_code_count'],
            cycle_count=stats['cycle_count'],
            result_json=result,
        )

        logger.info(
            'Scan created from %s.',
            source,
            extra={
                'scan_id': scan.pk,
                'user_id': request.user.pk,
                'event': 'scan.created',
            },
        )

        return redirect(
            'analyzer:graph_detail',
            pk=scan.pk
        )

    finally:

        if tmp_dir and os.path.isdir(tmp_dir):
            shutil.rmtree(
                tmp_dir,
                ignore_errors=True
            )


@login_required
def github_import(request):

    if request.method != 'POST':
        return redirect('analyzer:analysis')

    limited = _check_limit(
        request, 'github_import', identifier=str(request.user.pk)
    )
    if limited is not None:
        return limited

    repo_url = request.POST.get('github_url', '')

    try:

        imported = import_github_repository(repo_url)
        result = imported.scan_result
        stats = result['stats']

        scan = Scan.objects.create(
            user=request.user,
            name=_truncate_field(imported.scan_name),
            source_label=_truncate_field(imported.source_label),
            total_files=stats['total_files'],
            total_nodes=stats['total_nodes'],
            total_edges=stats['total_edges'],
            dead_code_count=stats['dead_code_count'],
            cycle_count=stats['cycle_count'],
            result_json=result,
        )

    except GitHubImportError as exc:

        messages.error(
            request,
            exc.user_message
        )
        return redirect('analyzer:analysis')

    except ScanTimeoutError:
        logger.warning(
            'GitHub repository scan exceeded the time limit.',
            extra={
                'user_id': request.user.pk,
                'event': 'scan.timeout',
            },
        )
        messages.error(
            request,
            'That repository took too long to analyze and exceeded the time '
            'limit. Try a smaller repository.'
        )
        return redirect('analyzer:analysis')

    except Exception:

        logger.exception(
            'Unexpected error while importing a GitHub repository.'
        )
        messages.error(
            request,
            'Something went wrong while importing that GitHub repository. '
            'Try again.'
        )
        return redirect('analyzer:analysis')

    logger.info(
        'Scan created from GitHub import.',
        extra={
            'scan_id': scan.pk,
            'user_id': request.user.pk,
            'event': 'scan.github_created',
        },
    )

    return redirect(
        'analyzer:graph_detail',
        pk=scan.pk
    )


@login_required
def graph_detail(request, pk):

    limited = _check_limit(
        request, 'graph_detail', identifier=str(request.user.pk)
    )
    if limited is not None:
        return limited

    scan = get_object_or_404(
        Scan,
        pk=pk,
        user=request.user
    )

    return render(
        request,
        'analyzer/graph.html',
        {'scan': scan}
    )


@login_required
def analysis(request):
    max_upload_bytes = int(settings.UPLOAD_MAX_ARCHIVE_BYTES)
    return render(
        request,
        'analyzer/analysis.html',
        {
            'max_upload_bytes': max_upload_bytes,
            'upload_limit_label': _format_upload_limit(max_upload_bytes),
        }
    )


@login_required
def history(request):

    scans = Scan.objects.filter(user=request.user).only(
        'id',
        'name',
        'source_label',
        'created_at',
        'total_files',
        'total_nodes',
        'total_edges',
        'dead_code_count',
        'cycle_count',
    )
    paginator = Paginator(scans, HISTORY_PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'analyzer/history.html',
        {
            'recent_scans': page_obj,
            'page_obj': page_obj,
            'is_paginated': paginator.num_pages > 1,
            'show_all': True,
        },
    )


@login_required
def delete_scan(request, pk):

    scan = get_object_or_404(
        Scan,
        pk=pk,
        user=request.user
    )

    if request.method == 'POST':
        limited = _check_limit(
            request, 'delete_scan', identifier=str(request.user.pk)
        )
        if limited is not None:
            return limited
        scan.delete()
        logger.info(
            'Scan deleted.',
            extra={
                'scan_id': pk,
                'user_id': request.user.pk,
                'event': 'scan.deleted',
            },
        )

        messages.success(
            request,
            'Scan deleted.'
        )
        if request.POST.get('next') == 'history':
            return redirect('analyzer:history')

    return redirect('analyzer:index')
