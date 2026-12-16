# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class GestionVehiculoConductorHistorial(models.Model):
    """Registro histórico de Conductor 1, Conductor 2 y Adulto Acompañante por vehículo."""
    _name = 'gestion.vehiculo.conductor.historial'
    _description = 'Historial de Conductores y Acompañantes'
    _order = 'date_start desc, id desc'

    expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Expediente Vehicular',
        required=True,
        ondelete='cascade',
        index=True,
    )
    vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle',
        string='Vehículo (Flota)',
        related='expediente_id.vehicle_id',
        store=True,
        readonly=True,
    )
    license_plate = fields.Char(
        string='Placa',
        related='expediente_id.license_plate',
        store=True,
        readonly=True,
    )
    contrato_id = fields.Many2one(
        comodel_name='gestion.contrato',
        string='Contrato',
        related='expediente_id.contrato_id',
        store=True,
        readonly=True,
    )
    slot = fields.Selection(
        selection=[
            ('driver_1', 'Conductor 1'),
            ('driver_2', 'Conductor 2'),
            ('acompanante', 'Adulto Acompañante'),
        ],
        string='Rol en Vehículo',
        required=True,
        default='driver_1',
    )
    driver_id = fields.Many2one(
        comodel_name='res.partner',
        string='Conductor / Acompañante',
        required=True,
        ondelete='restrict',
        index=True,
    )
    driver_vat = fields.Char(
        string='Identificación',
        related='driver_id.vat',
        readonly=True,
    )
    date_start = fields.Date(
        string='Fecha Inicio',
        required=True,
        default=fields.Date.context_today,
    )
    date_end = fields.Date(
        string='Fecha Fin / Retiro',
    )
    duration_days = fields.Integer(
        string='Días',
        compute='_compute_duration_days',
        store=False,
    )
    state = fields.Selection(
        selection=[
            ('vigente', 'Vigente'),
            ('finalizado', 'Finalizado'),
        ],
        string='Estado',
        compute='_compute_state',
        store=True,
    )
    reason = fields.Selection(
        selection=[
            ('asignacion', 'Asignación Inicial'),
            ('cambio_conductor', 'Cambio de Conductor'),
            ('cambio_placa', 'Cambio de Placa'),
            ('reemplazo_temporal', 'Reemplazo Temporal'),
            ('retiro', 'Retiro'),
        ],
        string='Motivo',
        default='asignacion',
    )
    notes = fields.Char(string='Observaciones')

    @api.depends('date_end')
    def _compute_state(self):
        """Marca como Vigente mientras no tenga fecha fin y Finalizado cuando se cierra."""
        for rec in self:
            rec.state = 'finalizado' if rec.date_end else 'vigente'

    @api.depends('date_start', 'date_end')
    def _compute_duration_days(self):
        """Calcula en vivo los días asignado (hasta date_end o hasta hoy si sigue vigente)."""
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.date_start:
                rec.duration_days = 0
                continue
            end_ref = rec.date_end or today
            rec.duration_days = max(0, (end_ref - rec.date_start).days)

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        """Impide registrar una fecha fin anterior a la fecha de inicio."""
        for rec in self:
            if rec.date_start and rec.date_end and rec.date_end < rec.date_start:
                raise ValidationError(
                    _('En el historial de "%s", la Fecha Fin no puede ser anterior a la Fecha Inicio.')
                    % (rec.driver_id.display_name or '')
                )


class FleetVehicleDriverHistory(models.Model):
    """Agrega Adulto Acompañante en Flota y registra automáticamente el historial en ambos sentidos."""
    _inherit = 'fleet.vehicle'

    # Mapa entre campo en fleet.vehicle y rol (slot) en el historial
    TRACKED_DRIVER_FIELDS = {
        'driver_id': 'driver_1',
        'future_driver_id': 'driver_2',
        'adulto_acompanante_id': 'acompanante',
    }

    adulto_acompanante_id = fields.Many2one(
        comodel_name='res.partner',
        string='Adulto Acompañante',
        tracking=True,
    )

    def _get_or_find_expediente(self):
        """Devuelve el expediente de gestion.vehiculo vinculado a este vehículo de Flota."""
        self.ensure_one()
        return self.env['gestion.vehiculo'].sudo().search(
            [('vehicle_id', '=', self.id)],
            limit=1,
        )

    def _log_slot_transition(self, expediente, slot, old_partner_id, new_partner_id, today):
        """Cierra la línea abierta del rol anterior (si existe) y abre la del nuevo conductor/acompañante."""
        if old_partner_id == new_partner_id:
            return

        Historial = self.env['gestion.vehiculo.conductor.historial'].sudo()

        # 1. Cerrar cualquier línea vigente del mismo rol en este vehículo
        open_lines = Historial.search([
            ('expediente_id', '=', expediente.id),
            ('slot', '=', slot),
            ('date_end', '=', False),
        ])
        if open_lines:
            close_vals = {'date_end': today}
            if not new_partner_id:
                close_vals['reason'] = 'retiro'
            elif old_partner_id:
                close_vals['reason'] = 'cambio_conductor'
            for line in open_lines:
                # Si la línea abierta tenía fecha de inicio posterior a hoy, ajusta fecha fin al menos igual
                line_vals = dict(close_vals)
                if line.date_start and line.date_start > today:
                    line_vals['date_end'] = line.date_start
                line.write(line_vals)

        # 2. Abrir línea nueva si quedó un conductor/acompañante asignado
        if new_partner_id:
            Historial.create({
                'expediente_id': expediente.id,
                'slot': slot,
                'driver_id': new_partner_id,
                'date_start': today,
                'date_end': False,
                'reason': 'cambio_conductor' if old_partner_id else 'asignacion',
            })

    @api.model_create_multi
    def create(self, vals_list):
        """Registra en el historial los conductores o acompañante definidos al crear el vehículo."""
        vehicles = super().create(vals_list)
        if not self.env.context.get('skip_driver_history_sync'):
            today = fields.Date.context_today(self)
            for vehicle in vehicles:
                expediente = vehicle._get_or_find_expediente()
                if not expediente:
                    continue
                for field_name, slot in self.TRACKED_DRIVER_FIELDS.items():
                    partner = vehicle[field_name]
                    if partner:
                        vehicle._log_slot_transition(expediente, slot, False, partner.id, today)
        return vehicles

    def write(self, vals):
        """Intercepta cambios en Conductor 1, Conductor 2 o Adulto Acompañante desde Flota o Expediente."""
        changed_fields = [f for f in self.TRACKED_DRIVER_FIELDS if f in vals]
        if not changed_fields or self.env.context.get('skip_driver_history_sync'):
            return super().write(vals)

        # Fotografía previa de los 3 roles antes de aplicar el cambio
        previous_state = {
            v.id: {f: v[f].id for f in changed_fields}
            for v in self
        }

        res = super().write(vals)

        today = fields.Date.context_today(self)
        for vehicle in self:
            expediente = vehicle._get_or_find_expediente()
            if not expediente:
                continue
            prev_map = previous_state.get(vehicle.id, {})
            for field_name in changed_fields:
                slot = self.TRACKED_DRIVER_FIELDS[field_name]
                old_pid = prev_map.get(field_name, False)
                new_pid = vehicle[field_name].id
                vehicle._log_slot_transition(expediente, slot, old_pid, new_pid, today)

        return res


class GestionVehiculoDriverHistory(models.Model):
    """Habilita edición bidireccional en Conductor 1, Conductor 2, Adulto Acompañante e historial."""
    _inherit = 'gestion.vehiculo'

    # Desbloquea la edición bidireccional sobre los campos related ya existentes hacia Flota
    driver_1_id = fields.Many2one(readonly=False)
    driver_2_id = fields.Many2one(readonly=False)

    adulto_acompanante_id = fields.Many2one(
        comodel_name='res.partner',
        string='Adulto Acompañante',
        related='vehicle_id.adulto_acompanante_id',
        store=True,
        readonly=False,
        tracking=True,
    )
    conductor_historial_ids = fields.One2many(
        comodel_name='gestion.vehiculo.conductor.historial',
        inverse_name='expediente_id',
        string='Historial de Conductores y Acompañantes',
    )

    def action_sync_current_drivers_to_history(self):
        """Crea la línea vigente inicial para los conductores/acompañantes que aún no figuren en el historial."""
        Historial = self.env['gestion.vehiculo.conductor.historial']
        today = fields.Date.context_today(self)
        created = 0

        for exp in self:
            slot_map = [
                ('driver_1', exp.driver_1_id),
                ('driver_2', exp.driver_2_id),
                ('acompanante', exp.adulto_acompanante_id),
            ]
            for slot, partner in slot_map:
                if not partner:
                    continue
                exists = Historial.search_count([
                    ('expediente_id', '=', exp.id),
                    ('slot', '=', slot),
                    ('driver_id', '=', partner.id),
                    ('date_end', '=', False),
                ])
                if not exists:
                    Historial.create({
                        'expediente_id': exp.id,
                        'slot': slot,
                        'driver_id': partner.id,
                        'date_start': today,
                        'date_end': False,
                        'reason': 'asignacion',
                    })
                    created += 1

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Historial sincronizado'),
                'message': _('Se registraron %s asignaciones vigentes en el historial.') % created,
                'type': 'success',
                'sticky': False,
            },
        }
