import logging
import os
import shutil
import tempfile

from django.conf import settings
from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required

from .models import Scan
from .services.archive_handler import extract_archive, find_effective_root
from .services.code_scanner import scan_project
from .services.github_errors import GitHubImportError, NoPythonFilesError
from .services.github_import import import_github_repository


logger = logging.getLogger(__name__)
SAMPLE_PROJECT_DIR = os.path.join(settings.BASE_DIR, 'sample_project')


def landing(request):
    return render(request, 'analyzer/landing.html')


@login_required
def index(request):
    scans = Scan.objects.filter(user=request.user)

    stats = {
        'total_projects': scans.count(),
        'total_files': sum(scan.total_files for scan in scans),
        'total_nodes': sum(scan.total_nodes for scan in scans),
        'total_dead_code': sum(scan.dead_code_count for scan in scans),
        'total_cycles': sum(scan.cycle_count for scan in scans),
    }

    recent_scans = scans[:8]

    return render(
        request,
        'analyzer/index.html',
        {
            'recent_scans': recent_scans,
            'stats': stats,
        }
    )


def _format_upload_limit(num_bytes):
    if num_bytes >= 1024 * 1024 and num_bytes % (1024 * 1024) == 0:
        return f'{num_bytes // (1024 * 1024)} MB'
    if num_bytes >= 1024 and num_bytes % 1024 == 0:
        return f'{num_bytes // 1024} KB'
    return f'{num_bytes} byte' if num_bytes == 1 else f'{num_bytes} bytes'


@login_required
def analyze(request):

    if request.method != 'POST':
        return redirect('analyzer:analysis')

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

            with open(zip_path, 'wb') as f:
                for chunk in uploaded.chunks():
                    f.write(chunk)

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

            label = uploaded.name
            name = uploaded.name.rsplit('.', 1)[0]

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
            name=name,
            source_label=label,
            total_files=stats['total_files'],
            total_nodes=stats['total_nodes'],
            total_edges=stats['total_edges'],
            dead_code_count=stats['dead_code_count'],
            cycle_count=stats['cycle_count'],
            result_json=result,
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

    repo_url = request.POST.get('github_url', '')

    try:

        imported = import_github_repository(repo_url)
        result = imported.scan_result
        stats = result['stats']

        scan = Scan.objects.create(
            user=request.user,
            name=imported.scan_name,
            source_label=imported.source_label,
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

    return redirect(
        'analyzer:graph_detail',
        pk=scan.pk
    )


@login_required
def graph_detail(request, pk):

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

    scans = Scan.objects.filter(
        user=request.user
    )

    return render(
        request,
        'analyzer/history.html',
        {
            'recent_scans': scans,
            'show_all': True
        }
    )


@login_required
def delete_scan(request, pk):

    scan = get_object_or_404(
        Scan,
        pk=pk,
        user=request.user
    )

    if request.method == 'POST':
        scan.delete()

        messages.success(
            request,
            'Scan deleted.'
        )
        if request.POST.get('next') == 'history':
            return redirect('analyzer:history')

    return redirect('analyzer:index')