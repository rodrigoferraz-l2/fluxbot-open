-- Executado no Supabase; segue funcionando mesmo com a VM indisponivel.
CREATE TABLE public.infra_backup_watchdog_state (
  id boolean PRIMARY KEY DEFAULT true CHECK (id),
  last_alert_sent_at timestamptz,
  last_attempt_at timestamptz,
  last_request_id bigint,
  last_kind text,
  last_result text
);
ALTER TABLE public.infra_backup_watchdog_state ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.infra_backup_watchdog_state FROM PUBLIC, anon, authenticated, service_role;
INSERT INTO public.infra_backup_watchdog_state(id) VALUES (true);

CREATE FUNCTION public.infra_backup_is_stale(p_last timestamptz, p_now timestamptz)
RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = ''
AS $$ SELECT p_last IS NULL OR p_last < p_now - interval '30 hours' $$;
REVOKE ALL ON FUNCTION public.infra_backup_is_stale(timestamptz,timestamptz) FROM PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.infra_check_backup(p_force_test boolean DEFAULT false)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
  s public.infra_backup_watchdog_state%ROWTYPE;
  last_copy timestamptz;
  response record;
  delivered boolean := false;
  token text;
  chat text;
  req bigint;
  message text;
BEGIN
  SELECT * INTO s FROM public.infra_backup_watchdog_state WHERE id FOR UPDATE;
  IF s.last_request_id IS NOT NULL THEN
    SELECT status_code, timed_out, content INTO response FROM net._http_response WHERE id=s.last_request_id;
    IF FOUND THEN
      BEGIN
        delivered := response.status_code=200 AND NOT coalesce(response.timed_out,true)
                     AND coalesce((response.content::jsonb->>'ok')::boolean,false);
      EXCEPTION WHEN OTHERS THEN delivered := false;
      END;
      UPDATE public.infra_backup_watchdog_state SET
        last_alert_sent_at=CASE WHEN delivered AND s.last_kind='stale' THEN now() ELSE last_alert_sent_at END,
        last_request_id=NULL,
        last_result=CASE WHEN delivered THEN 'delivered_'||s.last_kind ELSE 'delivery_failed' END
      WHERE id;
      IF delivered AND s.last_kind='stale' THEN s.last_alert_sent_at:=now(); END IF;
    ELSIF s.last_attempt_at > now()-interval '15 minutes' THEN
      RETURN 'awaiting_delivery';
    ELSE
      UPDATE public.infra_backup_watchdog_state SET last_request_id=NULL,last_result='delivery_unknown' WHERE id;
    END IF;
  END IF;
  SELECT max(created_at) INTO last_copy FROM storage.objects
  WHERE bucket_id='fluxboard-backups'
    AND name ~ '^daily/run-[0-9]{8}-[0-9]{6}-[0-9]+[.]verified[.]json$';
  IF NOT p_force_test AND NOT public.infra_backup_is_stale(last_copy,now()) THEN RETURN 'healthy'; END IF;
  IF NOT p_force_test AND (s.last_alert_sent_at > now()-interval '6 hours'
     OR s.last_attempt_at > now()-interval '30 minutes') THEN RETURN 'cooldown'; END IF;
  SELECT decrypted_secret INTO token FROM vault.decrypted_secrets WHERE name='telegram_bot_token' LIMIT 1;
  SELECT decrypted_secret INTO chat FROM vault.decrypted_secrets WHERE name='telegram_chat_id' LIMIT 1;
  IF token IS NULL OR chat IS NULL THEN
    UPDATE public.infra_backup_watchdog_state SET last_result='missing_alert_configuration' WHERE id;
    RETURN 'missing_alert_configuration';
  END IF;
  message := CASE WHEN p_force_test THEN
    'Teste controlado do backup FluxBoard: alerta de falha simulado. O backup real foi gerado e restaurado com sucesso.'
  ELSE 'Backup externo FluxBoard atrasado: nenhuma copia verificada nas ultimas 30 horas. Verificar o job da VM.' END;
  SELECT net.http_post(url:='https://api.telegram.org/bot'||token||'/sendMessage',
    headers:='{"Content-Type":"application/json"}'::jsonb,
    body:=jsonb_build_object('chat_id',chat,'text',message),timeout_milliseconds:=10000) INTO req;
  UPDATE public.infra_backup_watchdog_state SET last_request_id=req,last_attempt_at=now(),
    last_kind=CASE WHEN p_force_test THEN 'test' ELSE 'stale' END,last_result='queued' WHERE id;
  RETURN 'queued';
END $$;
REVOKE ALL ON FUNCTION public.infra_check_backup(boolean) FROM PUBLIC, anon, authenticated, service_role;
SELECT cron.schedule('infra-backup-check', '17,47 * * * *', 'SELECT public.infra_check_backup();');
