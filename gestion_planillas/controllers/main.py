# -*- coding: utf-8 -*-
import base64
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from odoo import Command, http, _
from odoo.exceptions import UserError, ValidationError
from odoo.http import request

from ..models.planilla import format_float_hhmm

_logger = logging.getLogger(__name__)

COLOMBIA_TZ = ZoneInfo('America/Bogota')
MAX_SUPPORT_BYTES = 5 * 1024 * 1024


def _now_colombia_float():
    """Devuelve (hora_float, texto_HH_MM, fecha_date) exacta del servidor en hora Colombia."""
    now_col = datetime.now(COLOMBIA_TZ)
    hour_float = round(now_col.hour + (now_col.minute / 60.0), 4)
    return hour_float, now_col.strftime('%H:%M'), now_col.date()


def _serialize_contract_portal_items(contrato, momento_filter, open_shift=None):
    """
    Lee los ítems activos del Contrato habilitados para el portal según el momento:
    - 'inicio': items con momento 'inicio' o 'cualquier_momento'
    - 'en_jornada': items con momento 'en_jornada' o 'cualquier_momento'
    - 'fin': items con momento 'fin' o 'cualquier_momento'
    Incluye además si el ítem ya fue registrado hoy en la jornada abierta.
    """
    if not contrato or not contrato.tarifa_ids:
        return []

    logged_map = {}
    if open_shift:
        for ln in open_shift.liquidacion_ids.filtered(lambda l: l.momento_registrado in ('inicio', 'en_jornada', 'fin')):
            logged_map.setdefault(ln.tarifa_id.id, []).append(ln.display_portal_summary)

    result = []
    for tarifa in contrato.tarifa_ids.filtered(
        lambda t: t.active and t.show_in_portal and t.portal_momento in (momento_filter, 'cualquier_momento')
    ):
        prev_entries = logged_map.get(tarifa.id, [])
        result.append({
            'tarifa_id': tarifa.id,
            'name': tarifa.name,
            'code': (tarifa.code or '').upper(),
            'momento': tarifa.portal_momento,
            'input_type': tarifa.portal_input_type or 'aplica_no_aplica',
            'is_required': bool(tarifa.portal_required) and (momento_filter != 'en_jornada'),
            'value_label': tarifa.portal_value_label or 'Valor / Cantidad',
            'value_placeholder': tarifa.portal_value_placeholder or '',
            'already_logged': bool(prev_entries),
            'logged_summary': ' | '.join(prev_entries),
        })
    return result


def _extract_contract_item_lines(contrato, momento_step, post, now_float=0.0, only_touched=False):
    """
    Extrae del POST los ítems configurados para este contrato y momento.
    Si only_touched=True (usado en /planilla/log_item durante la jornada), solo guarda
    los ítems que el conductor realmente tocó/llenó en esta visita, sin duplicar los demás.
    """
    if not contrato or not contrato.tarifa_ids:
        return [], {}, False

    commands = []
    extra_vals = {}
    tarifas = contrato.tarifa_ids.filtered(
        lambda t: t.active and t.show_in_portal and t.portal_momento in (momento_step, 'cualquier_momento')
    )

    for tarifa in tarifas:
        prefix = f'portal_tarifa_{tarifa.id}'
        aplica_raw = (post.get(f'{prefix}_aplica') or '').strip()
        val_raw = (post.get(f'{prefix}_val') or '').strip()
        in_type = tarifa.portal_input_type or 'aplica_no_aplica'

        if only_touched:
            if in_type in ('aplica_no_aplica', 'aplica_y_valor') and aplica_raw not in ('aplica', 'no_aplica'):
                continue
            if in_type in ('valor_numerico', 'texto') and not val_raw:
                continue

        aplica_val = 'aplica' if aplica_raw == 'aplica' else 'no_aplica'
        num_val = 0.0
        txt_val = False
        enforce_req = bool(tarifa.portal_required) and not only_touched

        if in_type == 'aplica_no_aplica':
            if enforce_req and aplica_raw not in ('aplica', 'no_aplica'):
                return [], {}, _('Debes marcar Aplica o No Aplica en el ítem "%s".') % tarifa.name

        elif in_type == 'aplica_y_valor':
            if enforce_req and aplica_raw not in ('aplica', 'no_aplica'):
                return [], {}, _('Debes seleccionar Aplica o No Aplica en el ítem "%s".') % tarifa.name
            if aplica_val == 'aplica':
                if enforce_req and not val_raw:
                    return [], {}, _('Debes ingresar un valor o detalle para el ítem "%s".') % tarifa.name
                if val_raw:
                    cleaned = val_raw.replace(',', '').replace('$', '').replace(' ', '')
                    try:
                        num_val = float(cleaned)
                    except ValueError:
                        txt_val = val_raw

        elif in_type == 'valor_numerico':
            if enforce_req and not val_raw:
                return [], {}, _('Debes ingresar un valor numérico en el ítem "%s".') % tarifa.name
            if val_raw:
                cleaned = val_raw.replace(',', '').replace('$', '').replace(' ', '')
                try:
                    num_val = float(cleaned)
                except ValueError:
                    return [], {}, _('El valor ingresado en "%s" debe ser un número válido.') % tarifa.name
                aplica_val = 'aplica' if num_val > 0 else 'no_aplica'

        elif in_type == 'texto':
            if enforce_req and not val_raw:
                return [], {}, _('Debes diligenciar el campo "%s".') % tarifa.name
            txt_val = val_raw or False
            aplica_val = 'aplica' if txt_val else 'no_aplica'

        commands.append(Command.create({
            'sequence': tarifa.sequence,
            'tarifa_id': tarifa.id,
            'momento_registrado': momento_step,
            'hora_registro': now_float,
            'aplica': aplica_val,
            'valor_reportado': num_val,
            'detalle_reportado': txt_val,
        }))

        if tarifa.item_role == 'flag_trayecto_especial' and aplica_val == 'aplica':
            extra_vals['is_special_trip'] = True

    return commands, extra_vals, False


class PlanillaPortalController(http.Controller):
    """App Web Móvil multi-ingreso: Iniciar Labor -> Registrar Desayuno/Almuerzo/Novedades -> Finalizar Labor."""

    @http.route('/planilla/manifest.webmanifest', type='http', auth='public', website=False, csrf=False)
    def planilla_pwa_manifest(self):
        manifest = {
            'name': 'Planilla Diaria Conductor',
            'short_name': 'Planilla Diaria',
            'start_url': '/planilla',
            'display': 'standalone',
            'background_color': '#0f172a',
            'theme_color': '#0f172a',
            'description': 'Registro de inicio, consumos en jornada y cierre de labor para conductores.',
        }
        return request.make_response(
            json.dumps(manifest),
            headers=[('Content-Type', 'application/manifest+json; charset=utf-8')],
        )

    @http.route(['/planilla', '/planilla/<string:placa>'], type='http', auth='public', website=False, csrf=True)
    def planilla_form(self, placa=None, **kwargs):
        Preop = request.env['gestion.preoperacional'].sudo()

        clean_plate = Preop._normalize_plate(placa) if placa else ''
        expediente = Preop.find_active_expediente_by_plate(clean_plate) if clean_plate else False

        active_plates = request.env['gestion.vehiculo'].sudo().search(
            [('state', '=', 'activo')],
            order='license_plate asc',
        ).mapped('license_plate')
        active_plates = [p for p in active_plates if p]

        _now_flt, now_hhmm, today_col = _now_colombia_float()

        values = {
            'prefill_plate': expediente.license_plate if expediente else clean_plate,
            'active_plates': active_plates,
            'today_str': today_col.strftime('%d/%m/%Y'),
            'server_time_str': now_hhmm,
            'csrf_token': request.csrf_token(),
            'error_message': kwargs.get('error', ''),
        }
        return request.render('gestion_planillas.planilla_mobile_form', values)

    @http.route('/planilla/api/validate', type='http', auth='public', methods=['POST'], website=False, csrf=False)
    def planilla_validate_api(self, **kwargs):
        try:
            payload = json.loads(request.httprequest.data.decode('utf-8') or '{}')
        except Exception:
            payload = kwargs

        Preop = request.env['gestion.preoperacional'].sudo()
        Planilla = request.env['gestion.planilla'].sudo()

        expediente = Preop.find_active_expediente_by_plate(payload.get('placa', ''))
        contacto = Preop.find_active_contacto_by_vat(payload.get('cedula', ''))
        _now_flt, now_hhmm, today_col = _now_colombia_float()

        preop_ok = False
        preop_msg = ''
        open_shift_data = {'has_open_shift': False}
        start_items = []
        mid_items = []
        finish_items = []

        if expediente:
            preop_ok, _preop_rec, preop_msg = Planilla.check_preoperacional_habilitado(expediente, target_date=today_col)
            contrato = expediente.contrato_id
            open_shift = Planilla.get_open_shift_today(expediente, target_date=today_col)

            start_items = _serialize_contract_portal_items(contrato, 'inicio', open_shift=open_shift)
            mid_items = _serialize_contract_portal_items(contrato, 'en_jornada', open_shift=open_shift)
            finish_items = _serialize_contract_portal_items(contrato, 'fin', open_shift=open_shift)

            if open_shift:
                logged_summary = [
                    f"{l.tarifa_id.name}: {l.display_portal_summary}"
                    for l in open_shift.liquidacion_ids.filtered(lambda x: x.momento_registrado in ('inicio', 'en_jornada'))
                ]
                open_shift_data = {
                    'has_open_shift': True,
                    'planilla_id': open_shift.id,
                    'planilla_ref': open_shift.name,
                    'hora_inicio_str': format_float_hhmm(open_shift.hora_inicio),
                    'km_inicial': int(open_shift.km_inicial or 0),
                    'driver_name': open_shift.driver_name or '',
                    'driver_vat': open_shift.driver_vat_input or (open_shift.contacto_id.vat if open_shift.contacto_id else ''),
                    'logged_items_summary': logged_summary,
                }

        response = {
            'server_time_str': now_hhmm,
            'vehicle_ok': bool(expediente),
            'vehicle_plate': expediente.license_plate if expediente else '',
            'vehicle_contrato': expediente.contrato_id.name if (expediente and expediente.contrato_id) else 'Sin contrato',
            'vehicle_supervisor': expediente.supervisor_id.name if (expediente and expediente.supervisor_id) else 'Sin supervisor',
            'last_odometer': int(expediente.vehicle_id.odometer or 0) if (expediente and expediente.vehicle_id) else 0,
            'preop_ok': preop_ok,
            'preop_msg': preop_msg,
            'driver_ok': bool(contacto),
            'driver_name': contacto.name if contacto else '',
            'start_items': start_items,
            'mid_items': mid_items,
            'finish_items': finish_items,
            **open_shift_data,
        }
        return request.make_json_response(response)

    @http.route('/planilla/start', type='http', auth='public', methods=['POST'], website=False, csrf=True)
    def planilla_start_shift(self, **post):
        """PASO 1: Inicia la jornada laboral estampando hora oficial Colombia y km inicial."""
        Preop = request.env['gestion.preoperacional'].sudo()
        Planilla = request.env['gestion.planilla'].sudo()

        plate_input = (post.get('placa') or '').strip()
        vat_input = (post.get('cedula') or '').strip()

        try:
            expediente = Preop.find_active_expediente_by_plate(plate_input)
            if not expediente:
                return self.planilla_form(placa=plate_input, error=_('No se encontró un vehículo ACTIVO con la placa "%s".') % plate_input)

            now_float, now_hhmm, today_col = _now_colombia_float()

            preop_ok, preop_rec, preop_msg = Planilla.check_preoperacional_habilitado(expediente, target_date=today_col)
            if not preop_ok:
                return self.planilla_form(placa=expediente.license_plate, error=preop_msg)

            existing_open = Planilla.get_open_shift_today(expediente, target_date=today_col)
            if existing_open:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('Ya tienes una jornada EN CURSO iniciada a las %s. Puedes registrar novedades o finalizar tu labor.') % format_float_hhmm(existing_open.hora_inicio),
                )

            contacto = Preop.find_active_contacto_by_vat(vat_input)
            if not contacto:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('No se encontró un conductor ACTIVO con la cédula "%s" en Gestión Contactos.') % vat_input,
                )

            try:
                km_inicial = float((post.get('km_inicial') or '0').strip())
            except ValueError:
                return self.planilla_form(placa=expediente.license_plate, error=_('El Kilometraje Inicial debe ser un número válido.'))

            last_odo = expediente.vehicle_id.odometer or 0.0
            if km_inicial < last_odo:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('El Kilometraje Inicial (%s km) no puede ser menor al último odómetro registrado (%s km).') % (
                        int(km_inicial), int(last_odo)
                    ),
                )

            item_commands, extra_vals, item_error = _extract_contract_item_lines(
                expediente.contrato_id, 'inicio', post, now_float=now_float, only_touched=False,
            )
            if item_error:
                return self.planilla_form(placa=expediente.license_plate, error=item_error)

            create_vals = {
                'date': today_col,
                'expediente_id': expediente.id,
                'contrato_id': expediente.contrato_id.id if expediente.contrato_id else False,
                'preoperacional_id': preop_rec.id if preop_rec else False,
                'driver_vat_input': vat_input,
                'contacto_id': contacto.id,
                'hora_inicio': now_float,
                'hora_salida': 0.0,
                'km_inicial': km_inicial,
                'km_final': 0.0,
                'state': 'en_curso',
                'origin': 'web',
                'liquidacion_ids': item_commands or False,
            }
            create_vals.update(extra_vals)
            record = Planilla.create(create_vals)

            return request.render('gestion_planillas.planilla_mobile_success', {
                'planilla': record,
                'step_mode': 'started',
                'stamped_time': now_hhmm,
                'saved_items_count': len(item_commands),
            })

        except (ValidationError, UserError) as err:
            request.env.cr.rollback()
            return self.planilla_form(placa=plate_input, error=str(err))
        except Exception as exc:
            request.env.cr.rollback()
            _logger.exception('Error iniciando labor en planilla web para placa %s', plate_input)
            return self.planilla_form(
                placa=plate_input,
                error=_('Ocurrió un error al iniciar la labor (%s). Intenta de nuevo.') % str(exc),
            )

    @http.route('/planilla/log_item', type='http', auth='public', methods=['POST'], website=False, csrf=True)
    def planilla_log_mid_shift_item(self, **post):
        """PASO INTERMEDIO (Multi-ingreso): Permite registrar Desayuno, Almuerzo, Peajes, etc. sin cerrar la jornada."""
        Preop = request.env['gestion.preoperacional'].sudo()
        Planilla = request.env['gestion.planilla'].sudo()

        plate_input = (post.get('placa') or '').strip()
        vat_input = (post.get('cedula') or '').strip()

        try:
            expediente = Preop.find_active_expediente_by_plate(plate_input)
            if not expediente:
                return self.planilla_form(placa=plate_input, error=_('No se encontró un vehículo ACTIVO con la placa "%s".') % plate_input)

            now_float, now_hhmm, today_col = _now_colombia_float()
            open_shift = Planilla.get_open_shift_today(expediente, target_date=today_col)
            if not open_shift:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('Primero debes pulsar "Iniciar Labor" para poder registrar consumos o novedades en tu jornada.'),
                )

            contacto = Preop.find_active_contacto_by_vat(vat_input)
            if not contacto:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('Verifica tu cédula de conductor registrada en Gestión Contactos.'),
                )

            item_commands, extra_vals, item_error = _extract_contract_item_lines(
                open_shift.contrato_id, 'en_jornada', post, now_float=now_float, only_touched=True,
            )
            if item_error:
                return self.planilla_form(placa=expediente.license_plate, error=item_error)

            if not item_commands:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('Selecciona al menos un ítem (por ejemplo Desayuno o Almuerzo) antes de guardar.'),
                )

            att_commands = []
            support_file = request.httprequest.files.get('mid_support_photo')
            if support_file and support_file.filename:
                raw_bytes = support_file.read(MAX_SUPPORT_BYTES + 1)
                if raw_bytes and len(raw_bytes) <= MAX_SUPPORT_BYTES:
                    att = request.env['ir.attachment'].sudo().create({
                        'name': support_file.filename,
                        'datas': base64.b64encode(raw_bytes),
                        'res_model': 'gestion.planilla',
                        'res_id': open_shift.id,
                    })
                    att_commands.append(Command.link(att.id))

            write_vals = {'liquidacion_ids': item_commands}
            if extra_vals.get('is_special_trip'):
                write_vals['is_special_trip'] = True
            if att_commands:
                write_vals['support_attachment_ids'] = att_commands

            open_shift.sudo().write(write_vals)

            return request.render('gestion_planillas.planilla_mobile_success', {
                'planilla': open_shift,
                'step_mode': 'logged_item',
                'stamped_time': now_hhmm,
                'saved_items_count': len(item_commands),
            })

        except (ValidationError, UserError) as err:
            request.env.cr.rollback()
            return self.planilla_form(placa=plate_input, error=str(err))
        except Exception as exc:
            request.env.cr.rollback()
            _logger.exception('Error registrando novedad en jornada para placa %s', plate_input)
            return self.planilla_form(
                placa=plate_input,
                error=_('Ocurrió un error al guardar el registro (%s). Intenta de nuevo.') % str(exc),
            )

    @http.route('/planilla/finish', type='http', auth='public', methods=['POST'], website=False, csrf=True)
    def planilla_finish_shift(self, **post):
        """PASO FINAL: Cierra la jornada laboral estampando hora salida, km final, ítems de cierre y firma."""
        Preop = request.env['gestion.preoperacional'].sudo()
        Planilla = request.env['gestion.planilla'].sudo()

        plate_input = (post.get('placa') or '').strip()
        vat_input = (post.get('cedula') or '').strip()

        try:
            expediente = Preop.find_active_expediente_by_plate(plate_input)
            if not expediente:
                return self.planilla_form(placa=plate_input, error=_('No se encontró un vehículo ACTIVO con la placa "%s".') % plate_input)

            now_float, now_hhmm, today_col = _now_colombia_float()
            open_shift = Planilla.get_open_shift_today(expediente, target_date=today_col)
            if not open_shift:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('No se encontró una jornada abierta (En Curso) para hoy en esta placa.'),
                )

            contacto = Preop.find_active_contacto_by_vat(vat_input)
            if not contacto:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('Verifica tu cédula de conductor registrada en Gestión Contactos.'),
                )

            try:
                km_final = float((post.get('km_final') or '0').strip())
            except ValueError:
                return self.planilla_form(placa=expediente.license_plate, error=_('El Kilometraje Final debe ser un número válido.'))

            if km_final < (open_shift.km_inicial or 0.0):
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('El Kilometraje Final (%s km) no puede ser menor al Kilometraje Inicial (%s km).') % (
                        int(km_final), int(open_shift.km_inicial)
                    ),
                )

            item_commands, extra_vals, item_error = _extract_contract_item_lines(
                open_shift.contrato_id, 'fin', post, now_float=now_float, only_touched=False,
            )
            if item_error:
                return self.planilla_form(placa=expediente.license_plate, error=item_error)

            signature_b64 = False
            sig_data = (post.get('driver_signature') or '').strip()
            if sig_data and ',' in sig_data:
                signature_b64 = sig_data.split(',', 1)[1]

            att_commands = []
            support_file = request.httprequest.files.get('support_photo')
            if support_file and support_file.filename:
                raw_bytes = support_file.read(MAX_SUPPORT_BYTES + 1)
                if raw_bytes and len(raw_bytes) <= MAX_SUPPORT_BYTES:
                    att = request.env['ir.attachment'].sudo().create({
                        'name': support_file.filename,
                        'datas': base64.b64encode(raw_bytes),
                        'res_model': 'gestion.planilla',
                        'res_id': open_shift.id,
                    })
                    att_commands.append(Command.link(att.id))

            finish_vals = {
                'hora_salida': now_float,
                'km_final': km_final,
                'is_special_trip': bool(open_shift.is_special_trip or extra_vals.get('is_special_trip')),
                'observations': (post.get('observations') or '').strip() or open_shift.observations,
                'driver_signature': signature_b64 or open_shift.driver_signature,
                'state': 'enviada',
            }
            if att_commands:
                finish_vals['support_attachment_ids'] = att_commands
            if item_commands:
                finish_vals['liquidacion_ids'] = item_commands

            open_shift.action_finish_from_portal(finish_vals)

            return request.render('gestion_planillas.planilla_mobile_success', {
                'planilla': open_shift,
                'step_mode': 'finished',
                'stamped_time': now_hhmm,
                'saved_items_count': len(item_commands),
            })

        except (ValidationError, UserError) as err:
            request.env.cr.rollback()
            return self.planilla_form(placa=plate_input, error=str(err))
        except Exception as exc:
            request.env.cr.rollback()
            _logger.exception('Error finalizando labor en planilla web para placa %s', plate_input)
            return self.planilla_form(
                placa=plate_input,
                error=_('Ocurrió un error al finalizar la labor (%s). Intenta de nuevo.') % str(exc),
            )
