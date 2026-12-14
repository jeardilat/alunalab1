# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class FleetVehicle(models.Model):
    """Extensión ligera de Flota: propietario, motor, matrícula única y creación automática del Expediente."""
    _inherit = 'fleet.vehicle'

    # Campos sincronizados bidireccionalmente con gestion.vehiculo
    owner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Nombre Propietario',
        tracking=True,
    )
    engine_displacement = fields.Char(
        string='Cilindraje',
        tracking=True,
    )
    engine_number = fields.Char(
        string='Número Motor',
        tracking=True,
    )

    expediente_ids = fields.One2many(
        comodel_name='gestion.vehiculo',
        inverse_name='vehicle_id',
        string='Expedientes Vehiculares',
    )
    expediente_expired_count = fields.Integer(
        string='Documentos Vencidos',
        compute='_compute_expediente_expired_count',
    )

    @api.constrains('license_plate')
    def _check_unique_license_plate(self):
        """Impide guardar dos vehículos con la misma matrícula (sin distinguir mayúsculas/espacios)."""
        for vehicle in self:
            if not vehicle.license_plate:
                continue
            plate_clean = vehicle.license_plate.strip()
            if not plate_clean:
                continue
            duplicate = self.search([
                ('license_plate', '=ilike', plate_clean),
                ('id', '!=', vehicle.id),
            ], limit=1)
            if duplicate:
                raise ValidationError(
                    _("ERROR: Matrícula '%s' ya existe. Verifique.") % vehicle.license_plate
                )

    @api.depends('expediente_ids.doc_expired_count')
    def _compute_expediente_expired_count(self):
        for vehicle in self:
            vehicle.expediente_expired_count = sum(
                vehicle.expediente_ids.mapped('doc_expired_count')
            )

    @api.model_create_multi
    def create(self, vals_list):
        """Al crear cualquier vehículo en Flota, crea automáticamente su Expediente."""
        vehicles = super().create(vals_list)
        Expediente = self.env['gestion.vehiculo'].sudo()
        for vehicle in vehicles:
            if not Expediente.search([('vehicle_id', '=', vehicle.id)], limit=1):
                Expediente.create({'vehicle_id': vehicle.id})
        return vehicles

    def action_open_expediente(self):
        """Abre el Expediente del vehículo (y lo crea al instante si era un vehículo antiguo)."""
        self.ensure_one()
        Expediente = self.env['gestion.vehiculo']
        expediente = Expediente.search([('vehicle_id', '=', self.id)], limit=1)
        if not expediente:
            expediente = Expediente.create({'vehicle_id': self.id})

        return {
            'type': 'ir.actions.act_window',
            'name': _('Expediente Vehicular'),
            'res_model': 'gestion.vehiculo',
            'res_id': expediente.id,
            'view_mode': 'form',
            'target': 'current',
        }
