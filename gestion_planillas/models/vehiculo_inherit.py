# -*- coding: utf-8 -*-
from urllib.parse import quote
from odoo import api, fields, models, _


class GestionVehiculoPlanillas(models.Model):
    """Conecta cada Expediente Vehicular con el historial acumulado de sus Planillas Diarias y Producción."""
    _inherit = 'gestion.vehiculo'

    planilla_ids = fields.One2many(
        comodel_name='gestion.planilla',
        inverse_name='expediente_id',
        string='Historial de Planillas Diarias',
    )
    planilla_count = fields.Integer(
        string='Planillas',
        compute='_compute_planilla_stats',
    )
    total_planilla_km = fields.Float(
        string='Km Acumulados (Planillas)',
        compute='_compute_planilla_stats',
        digits=(12, 0),
    )
    total_planilla_hours = fields.Float(
        string='Horas Acumuladas (Planillas)',
        compute='_compute_planilla_stats',
        digits=(10, 2),
    )
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        string='Moneda',
        compute='_compute_currency_id',
    )
    total_planilla_amount = fields.Monetary(
        string='Producción Acumulada ($)',
        compute='_compute_planilla_stats',
        currency_field='currency_id',
    )
    planilla_portal_url = fields.Char(
        string='Enlace Planilla Móvil',
        compute='_compute_planilla_portal_url',
    )

    def _compute_currency_id(self):
        """Obtiene la moneda desde el vehículo de flota o la compañía activa (sin requerir company_id en gestion.vehiculo)."""
        default_currency = self.env.company.currency_id
        for rec in self:
            rec.currency_id = (rec.vehicle_id.company_id.currency_id if rec.vehicle_id else False) or default_currency

    @api.depends('license_plate')
    def _compute_planilla_portal_url(self):
        base_url = self._get_safe_base_url() if hasattr(self, '_get_safe_base_url') else ''
        for rec in self:
            clean_plate = ''.join(ch for ch in (rec.license_plate or '').upper() if ch.isalnum())
            if base_url and clean_plate:
                rec.planilla_portal_url = f'{base_url}/planilla/{clean_plate}'
            elif clean_plate:
                rec.planilla_portal_url = f'/planilla/{clean_plate}'
            else:
                rec.planilla_portal_url = False

    @api.depends('planilla_ids', 'planilla_ids.state', 'planilla_ids.km_recorridos', 'planilla_ids.horas_trabajadas', 'planilla_ids.total_liquidado')
    def _compute_planilla_stats(self):
        """Totaliza planillas válidas (no anuladas) dentro de la ficha del vehículo."""
        for rec in self:
            valid = rec.planilla_ids.filtered(lambda p: p.state != 'anulada')
            rec.planilla_count = len(valid)
            rec.total_planilla_km = sum(valid.mapped('km_recorridos'))
            rec.total_planilla_hours = sum(valid.mapped('horas_trabajadas'))
            rec.total_planilla_amount = sum(valid.mapped('total_liquidado'))

    def action_open_planillas(self):
        """Abre el historial de planillas diarias de este vehículo."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Planillas Diarias — %s') % (self.license_plate or self.display_name),
            'res_model': 'gestion.planilla',
            'view_mode': 'list,kanban,form',
            'domain': [('expediente_id', '=', self.id)],
            'context': {'default_expediente_id': self.id},
            'target': 'current',
        }

    def action_share_planilla_whatsapp(self):
        """Abre WhatsApp con el enlace directo de la planilla móvil de esta placa."""
        self.ensure_one()
        plate = self.license_plate or self.display_name
        url = self.planilla_portal_url or '/planilla'
        driver = self.driver_1_id
        msg = quote(
            _('Hola%(greet)s, diligencia tu Planilla Diaria del vehículo %(plate)s en este enlace '
              '(recuerda haber completado primero el preoperacional de hoy):\n%(url)s') % {
                'greet': f' {driver.name}' if driver else '',
                'plate': plate,
                'url': url,
            }
        )
        return {
            'type': 'ir.actions.act_url',
            'url': f'https://wa.me/?text={msg}',
            'target': 'new',
        }


class GestionContratoPlanillas(models.Model):
    """Agrega el conteo y acceso directo a las Planillas Diarias desde la ficha del Contrato."""
    _inherit = 'gestion.contrato'

    planilla_ids = fields.One2many(
        comodel_name='gestion.planilla',
        inverse_name='contrato_id',
        string='Planillas Diarias',
    )
    planilla_count = fields.Integer(
        string='Planillas',
        compute='_compute_planilla_count',
    )

    @api.depends('planilla_ids')
    def _compute_planilla_count(self):
        for rec in self:
            rec.planilla_count = len(rec.planilla_ids)

    def action_open_planillas(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Planillas — %s') % (self.name or ''),
            'res_model': 'gestion.planilla',
            'view_mode': 'list,kanban,form',
            'domain': [('contrato_id', '=', self.id)],
            'context': {'default_contrato_id': self.id},
            'target': 'current',
        }
