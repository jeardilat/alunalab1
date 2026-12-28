# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class GestionMantenimientoConfig(models.Model):
    """Parámetros globales de mantenimiento y bloqueos de despacho editables desde el menú Configuración."""
    _name = 'gestion.mantenimiento.config'
    _description = 'Parámetros de Mantenimiento de Flota'
    _rec_name = 'name'

    name = fields.Char(
        string='Configuración',
        required=True,
        default='Parámetros de Mantenimiento (Res. 315 / 378 de 2013)',
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Empresa',
        required=True,
        default=lambda self: self.env.company,
    )

    # Periodicidad Preventiva (Tiempo y Kilometraje)
    preventive_interval_months = fields.Integer(
        string='Periodicidad Preventiva (Meses)',
        default=2,
        required=True,
        help='Máximo legal: 2 meses (Resolución 315 de 2013, Art. 3). Puede ser menor (ej. 1 mes) si la empresa lo define.',
    )
    alert_days_before = fields.Integer(
        string='Días de Alerta Anticipada',
        default=15,
        required=True,
        help='Número de días antes del vencimiento bimestral para pasar el vehículo a estado Por Vencer.',
    )
    enable_km_control = fields.Boolean(
        string='Activar Control por Kilometraje',
        default=True,
        help='Además del periodo bimestral, calcula el próximo mantenimiento por kilómetros recorridos.',
    )
    preventive_interval_km = fields.Float(
        string='Periodicidad por Kilometraje (Km)',
        digits=(10, 0),
        default=5000.0,
        help='Ej: 5000 km desde el último mantenimiento preventivo aprobado.',
    )
    alert_km_before = fields.Float(
        string='Km de Alerta Anticipada',
        digits=(10, 0),
        default=500.0,
        help='Avisa cuando falten menos de estos kilómetros para cumplir el tope.',
    )

    # Bloqueos de Despacho (FUEC y Planillas Diarias)
    block_dispatch_pending_corrective = fields.Boolean(
        string='Bloquear FUEC y Planillas por Correctivo sin Aprobar',
        default=True,
        help='Obligatorio por Art. 2 Res. 315/2013: impide despachar vehículos con reparaciones correctivas o fallas en vía sin validación de la empresa.',
    )
    block_dispatch_expired_preventive = fields.Boolean(
        string='Bloquear FUEC y Planillas por Preventivo Bimestral Vencido',
        default=True,
        help='Impide autorizar FUEC o iniciar labor en /planilla cuando el mantenimiento preventivo bimestral está vencido.',
    )
    block_dispatch_missing_preventive = fields.Boolean(
        string='Bloquear si el Vehículo aún no tiene Primer Preventivo',
        default=False,
        help='Déjalo apagado mientras cargas el historial inicial de tu flota; actívalo cuando todos los vehículos tengan su primer registro.',
    )
    block_dispatch_km_exceeded = fields.Boolean(
        string='Bloquear FUEC y Planillas si Supera el Tope de Km',
        default=False,
        help='Si está activo, también bloquea el despacho cuando el odómetro supera el próximo kilometraje preventivo.',
    )

    # Reglas de Auditoría Legal (Res. 378 de 2013)
    require_engineer_preventive = fields.Boolean(
        string='Exigir Ingeniero Mecánico y Matrícula en Preventivos',
        default=True,
        help='Art. 3 Res. 315/2013: obliga a consignar nombre y matrícula profesional del ingeniero mecánico.',
    )
    require_real_intervention_lines = fields.Boolean(
        string='Prohibir Inspección Simple como Preventivo',
        default=True,
        help='Res. 378/2013: exige al menos una línea de reparación, sustitución, calibración o cambio de fluidos para aprobar un preventivo.',
    )

    @api.constrains('preventive_interval_months', 'alert_days_before', 'preventive_interval_km', 'alert_km_before')
    def _check_parameters(self):
        for rec in self:
            if rec.preventive_interval_months < 1 or rec.preventive_interval_months > 2:
                raise ValidationError(
                    _('Por Resolución 315 de 2013 (Art. 3), la periodicidad preventiva debe estar entre 1 y 2 meses máximo.')
                )
            if rec.alert_days_before < 0:
                raise ValidationError(_('Los días de alerta anticipada no pueden ser negativos.'))
            if rec.enable_km_control and rec.preventive_interval_km <= 0:
                raise ValidationError(_('Si activas el control por kilometraje, la periodicidad en Km debe ser mayor a 0.'))
            if rec.alert_km_before < 0:
                raise ValidationError(_('Los kilómetros de alerta anticipada no pueden ser negativos.'))

    @api.model
    def get_active_config(self, company=None):
        """Devuelve la configuración activa para la empresa o crea una por defecto si no existe."""
        target_company = company or self.env.company
        cfg = self.sudo().search([('company_id', '=', target_company.id)], limit=1)
        if not cfg:
            cfg = self.sudo().search([], limit=1)
        if not cfg:
            cfg = self.sudo().create({'company_id': target_company.id})
        return cfg

    def write(self, vals):
        """Al cambiar parámetros desde Configuración, recalcula el estado preventivo de los vehículos activos."""
        res = super().write(vals)
        vehicles = self.env['gestion.vehiculo'].sudo().search([('state', '=', 'activo')])
        if vehicles:
            vehicles._compute_maintenance_summary()
        return res
