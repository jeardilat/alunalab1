# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class GestionVencimientosConfig(models.Model):
    """Rangos editables del semáforo y cron diario para refrescar colores y vigencias automáticamente."""
    _name = 'gestion.vencimientos.config'
    _description = 'Configuración de Semáforo de Vencimientos'

    name = fields.Char(
        string='Nombre de Configuración',
        required=True,
        default='Semáforo Estándar de Vencimientos',
    )
    days_orange = fields.Integer(
        string='Crítico - Naranja (hasta X días)',
        required=True,
        default=5,
        help='Documentos que vencen entre 1 y este número de días se muestran en Naranja.',
    )
    days_purple = fields.Integer(
        string='Próximo - Morado (hasta X días)',
        required=True,
        default=15,
        help='Documentos entre el rango Naranja y este número de días se muestran en Morado.',
    )
    days_green = fields.Integer(
        string='Por Renovar - Verde (hasta X días)',
        required=True,
        default=30,
        help='Documentos entre el rango Morado y este número de días se muestran en Verde; superiores quedan Al Día.',
    )
    active = fields.Boolean(string='Activo', default=True)

    @api.constrains('days_orange', 'days_purple', 'days_green')
    def _check_thresholds_order(self):
        """Asegura que los rangos de días estén en orden ascendente lógico."""
        for rec in self:
            if rec.days_orange < 1:
                raise ValidationError(_('El rango Naranja debe ser al menos de 1 día.'))
            if not (rec.days_orange < rec.days_purple < rec.days_green):
                raise ValidationError(
                    _('Los rangos deben ir en orden ascendente: Naranja < Morado < Verde '
                      '(ejemplo: 5 < 15 < 30).')
                )

    @api.model
    def get_active_thresholds(self):
        """Devuelve un diccionario con los límites de días vigentes para el tablero."""
        cfg = self.search([('active', '=', True)], limit=1)
        if not cfg:
            return {'days_orange': 5, 'days_purple': 15, 'days_green': 30}
        return {
            'days_orange': cfg.days_orange,
            'days_purple': cfg.days_purple,
            'days_green': cfg.days_green,
        }

    # -------------------------------------------------------------------------
    # ACTUALIZACIÓN AUTOMÁTICA DIARIA DE COLORES, ESTADOS Y CONTADORES KPI
    # -------------------------------------------------------------------------
    @api.model
    def _cron_refresh_daily_colors(self):
        """Recalcula automáticamente días, colores y contadores KPI sin modificar fechas ni crear alertas."""
        veh_docs_count = 0
        vehicles_count = 0
        contact_docs_count = 0
        contacts_count = 0

        # 1. Refrescar documentos y expedientes de Gestión Vehículos
        if 'gestion.vehiculo.documento' in self.env:
            veh_docs = self.env['gestion.vehiculo.documento'].search([('active', '=', True)])
            veh_docs_count = len(veh_docs)
            if veh_docs and hasattr(veh_docs, '_compute_expiration_status'):
                veh_docs._compute_expiration_status()

        if 'gestion.vehiculo' in self.env:
            expedientes = self.env['gestion.vehiculo'].search([])
            vehicles_count = len(expedientes)
            if expedientes:
                if hasattr(expedientes, 'action_recompute_expirations'):
                    try:
                        expedientes.action_recompute_expirations()
                    except Exception:
                        for exp in expedientes:
                            exp.action_recompute_expirations()
                if hasattr(expedientes, '_compute_kpi_docs_counts'):
                    expedientes._compute_kpi_docs_counts()

        # 2. Refrescar documentos y fichas de Gestión Contactos
        if 'gestion.contacto.documento' in self.env:
            con_docs = self.env['gestion.contacto.documento'].search([('active', '=', True)])
            contact_docs_count = len(con_docs)
            if con_docs:
                con_docs._compute_status()
                contactos = con_docs.mapped('contacto_id')
                contacts_count = len(contactos)
                contactos._compute_docs_summary()

        return {
            'vehicles': vehicles_count,
            'vehicle_docs': veh_docs_count,
            'contacts': contacts_count,
            'contact_docs': contact_docs_count,
        }

    def action_refresh_colors_now(self):
        """Botón manual para ejecutar el refresco de colores y vigencias al instante."""
        stats = self._cron_refresh_daily_colors()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Vigencias y colores actualizados'),
                'message': _(
                    'Vehículos revisados: %s (%s docs) · Contactos revisados: %s (%s docs).'
                ) % (
                    stats['vehicles'],
                    stats['vehicle_docs'],
                    stats['contacts'],
                    stats['contact_docs'],
                ),
                'type': 'success',
                'sticky': False,
            },
        }
