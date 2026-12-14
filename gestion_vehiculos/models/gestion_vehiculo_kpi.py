# -*- coding: utf-8 -*-
from odoo import api, fields, models


class GestionVehiculoKpi(models.Model):
    """Agrega los contadores de documentos para el widget interactivo OWL 3 de Gestión Vehículos."""
    _inherit = 'gestion.vehiculo'

    kpi_docs_total = fields.Integer(
        string='Total Documentos Activos',
        compute='_compute_kpi_docs_counts',
        store=True,
    )
    kpi_docs_valid = fields.Integer(
        string='Documentos Vigentes',
        compute='_compute_kpi_docs_counts',
        store=True,
    )
    kpi_docs_expiring = fields.Integer(
        string='Documentos Por Vencer',
        compute='_compute_kpi_docs_counts',
        store=True,
    )
    kpi_docs_expired = fields.Integer(
        string='Documentos Vencidos',
        compute='_compute_kpi_docs_counts',
        store=True,
    )

    @api.depends(
        'documento_ids',
        'documento_ids.active',
        'documento_ids.expiration_date',
        'documento_ids.status',
    )
    def _compute_kpi_docs_counts(self):
        """Calcula en tiempo real cuántos documentos están vigentes, por vencer y vencidos."""
        for rec in self:
            active_docs = rec.documento_ids.filtered(
                lambda d: d.active and d.status != 'no_aplica'
            )
            valid = active_docs.filtered(lambda d: d.status == 'vigente')
            expiring = active_docs.filtered(
                lambda d: d.status in ('por_vencer', 'proximo', 'proximo_vencer')
            )
            expired = active_docs.filtered(lambda d: d.status == 'vencido')

            rec.kpi_docs_total = len(active_docs)
            rec.kpi_docs_valid = len(valid)
            rec.kpi_docs_expiring = len(expiring)
            rec.kpi_docs_expired = len(expired)
