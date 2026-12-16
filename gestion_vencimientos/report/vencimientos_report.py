# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ReportVencimientosMatrix(models.AbstractModel):
    """Mantiene el reporte PDF horizontal para el Tablero Completo JS conservado."""
    _name = 'report.gestion_vencimientos.report_vencimientos_matrix'
    _description = 'Reporte PDF Matriz Horizontal de Vencimientos'

    @api.model
    def _get_report_values(self, docids, data=None):
        filters = data or {}
        dashboard = self.env['gestion.vencimientos.dashboard']
        payload = dashboard.get_pdf_report_data(
            tab=filters.get('tab', 'vehicles'),
            only_active=filters.get('only_active', True),
            search_query=filters.get('search_query', ''),
            contrato_filter=filters.get('contrato_filter', ''),
            supervisor_filter=filters.get('supervisor_filter', ''),
            role_filter=filters.get('role_filter', ''),
            status_filter=filters.get('status_filter', 'all'),
            selected_doc_codes=filters.get('selected_doc_codes'),
            record_ids=filters.get('record_ids'),
        )
        companies = self.env['res.company'].browse(docids) if docids else self.env.company
        company = companies[:1] or self.env.company

        return {
            'doc_ids': companies.ids,
            'doc_model': 'res.company',
            'docs': companies,
            'company': company,
            **payload,
        }


class ReportVencimientosEjecutivo(models.AbstractModel):
    """Prepara el Informe Ejecutivo Vertical agrupado por Supervisor y Proyecto."""
    _name = 'report.gestion_vencimientos.report_vencimientos_ejecutivo'
    _description = 'Informe Ejecutivo Vertical de Vencimientos'

    ROLE_LABELS = {
        'conductor': 'Conductor',
        'propietario': 'Propietario',
        'propietario_conductor': 'Propietario Conductor',
        'adulto_acompanante': 'Adulto Acompañante',
        'administrativo': 'Administrativo',
    }

    SEMAPHORE_LABELS = {
        'rojo': 'Vencido / Falta',
        'naranja': 'Crítico',
        'morado': 'Próximo',
        'verde': 'Por Renovar',
        'gris': 'Al Día',
    }

    @api.model
    def _get_report_values(self, docids, data=None):
        items = self.env['gestion.vencimientos.item'].browse(docids).exists()
        today = fields.Date.context_today(self)
        thresholds = self.env['gestion.vencimientos.config'].get_active_thresholds()
        dashboard = self.env['gestion.vencimientos.dashboard']

        scopes = set(items.mapped('scope'))
        is_vehicles = (scopes == {'vehiculo'})
        is_contacts = (scopes == {'contacto'})
        if is_vehicles:
            report_subtitle = 'Informe Ejecutivo de Vencimientos — VEHÍCULOS'
        elif is_contacts:
            report_subtitle = 'Informe Ejecutivo de Vencimientos — CONTACTOS Y CONDUCTORES'
        else:
            report_subtitle = 'Informe Ejecutivo Consolidado de Vencimientos'

        kpi = {'total': len(items), 'rojo': 0, 'naranja': 0, 'morado': 0, 'verde': 0, 'gris': 0}
        for it in items:
            if it.semaphore in kpi:
                kpi[it.semaphore] += 1

        sorted_items = sorted(
            items,
            key=lambda it: (
                (it.supervisor_id.name or 'ZZZ').lower(),
                (it.contrato_id.name or 'ZZZ').lower(),
                it.severity_order or 9,
                it.expiration_date or fields.Date.from_string('2999-12-31'),
                (it.subject_name or '').lower(),
                (it.doc_name or '').lower(),
            ),
        )

        groups_map = {}
        ordered_groups = []
        for it in sorted_items:
            proj_name = it.contrato_id.name if it.contrato_id else 'Sin Contrato'
            sup_name = it.supervisor_id.name if it.supervisor_id else 'N/A'
            if proj_name not in groups_map:
                entry = {
                    'contrato': proj_name,
                    'supervisor': sup_name,
                    'rojo_count': 0,
                    'naranja_count': 0,
                    'rows': [],
                }
                groups_map[proj_name] = entry
                ordered_groups.append(entry)
            else:
                if groups_map[proj_name]['supervisor'] == 'N/A' and sup_name != 'N/A':
                    groups_map[proj_name]['supervisor'] = sup_name

            if it.semaphore == 'rojo':
                groups_map[proj_name]['rojo_count'] += 1
            elif it.semaphore == 'naranja':
                groups_map[proj_name]['naranja_count'] += 1

            secondary_info = (
                it.partner_detail or 'Sin conductor'
                if it.scope == 'vehiculo'
                else (
                    f"{self.ROLE_LABELS.get(it.role_type, it.role_type or '')}"
                    + (f" · {it.partner_detail}" if it.partner_detail else "")
                )
            )
            groups_map[proj_name]['rows'].append({
                'subject_name': it.subject_name or '',
                'subject_subtitle': it.subject_subtitle or '',
                'doc_name': it.doc_name or '',
                'date_text': it.expiration_date.strftime('%d-%m-%Y') if it.expiration_date else 'Falta',
                'status_detail': it.status_detail or '',
                'semaphore': it.semaphore or 'gris',
                'semaphore_label': self.SEMAPHORE_LABELS.get(it.semaphore, ''),
                'secondary_info': secondary_info or '—',
            })

        return {
            'doc_ids': items.ids,
            'doc_model': 'gestion.vencimientos.item',
            'docs': items,
            'company': self.env.company,
            'today_long': dashboard._format_spanish_long_date(today),
            'report_subtitle': report_subtitle,
            'is_vehicles': is_vehicles,
            'config': thresholds,
            'kpi': kpi,
            'groups': ordered_groups,
        }
