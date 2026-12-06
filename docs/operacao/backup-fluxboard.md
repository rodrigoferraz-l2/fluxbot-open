# Recuperação do FluxBoard

## Diagnóstico de 25/09/2026

A VM executa `scripts/backup_diario.sh` diariamente às 03:15 UTC pelo arquivo
`/etc/cron.d/fluxbot-monitor`. Não havia `.env.backup` nem FLUXBOARD_PG_URL no `.env`.
Nenhum arquivo `fluxboard-*.dump` existia em `/opt/backups`. Havia 15 backups SQLite;
o mais recente era de 25/09. Isso não atesta ausência de cópias em outros destinos.
Os clientes pg_dump e pg_restore instalados eram 17.10. A versão efetiva do servidor
Postgres ainda deve ser conferida ao estabelecer a conexão.

## Garantias do script

Configuração ausente/vazia, falha do SQLite, compressão, dump e validação retornam
código não zero. Arquivos são preparados em diretório privado temporário, validados
e publicados por rename. A retenção só ocorre quando ambos os backups são válidos.
Uma falha não remove backups antigos. Dumps preservam ACLs e ownership; o destino de
restauração precisa preparar roles compatíveis. A listagem do dump verifica formato,
mas não prova restauração. URL e erros brutos do Postgres não são registrados.

Alertas reutilizam o canal configurado. Erro HTTP ou resposta Telegram sem `ok: true`
é registrado como entrega não confirmada. Heartbeat só ocorre após sucesso completo;
falha de transporte retorna erro. Não há heartbeat sem HC_BACKUP_URL configurada.

Teste sem rede e sem credenciais reais:

```bash
bash tests/shell/test_backup_diario.sh
```

## Bloqueios para concluir a recuperação

1. Localizar a credencial Postgres ou provisionar acesso próprio por canal seguro.
   Não redefinir a senha do banco por conveniência. Guardar FLUXBOARD_PG_URL em
   `/opt/fluxbot/.env.backup`, root e modo 600, sem imprimir o valor.
2. Conferir versão e permissões, produzir dump completo e validar seu conteúdo.
3. Configurar e verificar uma cópia externa privada e sua retenção. O script atual
   apenas gera cópias locais. Não enviar dados a um destino novo sem definir acesso.
4. Ensaiar restauração isolada, sem saída de rede, cron ou webhooks. Comparar contagens,
   somas, referências, roles, policies e grants; testar permissões médico/gestão.
5. Validar separadamente Auth, arquivos Storage e configurações/segredos. Um dump não
   cobre todos os serviços. Medir tempo e perda possível antes de definir RPO/RTO.
6. Testar entrega de alerta com destino e mensagem autorizados. Testes simulados não
   provam entrega real. Confirmar também o monitor externo de ausência de execução.

Nunca restaurar sobre produção para validar o backup. Não avançar a etapa 2 do plano
apenas porque este patch passou nos testes: recuperação continua sem comprovação.

## Acesso e recuperação em 28/09/2026

Acesso restabelecido com usuário exclusivo `fluxboard_backup`, LOGIN/BYPASSRLS,
`pg_read_all_data`, limite de duas conexões e transações somente leitura por padrão.
Nenhuma senha principal foi redefinida. A credencial foi gerada no Postgres e
transportada por criptografia assimétrica, decifrada somente na VM. A tabela de
transporte foi removida. Não há senha em código, argumentos de processo ou relatório.

Na VM, `.env.backup` contém `FLUXBOARD_PG_URL=service=fluxboard_backup`. Os parâmetros
e a senha ficam em `/opt/fluxbot/.pg_service.conf`, modo 600. O script exporta
PGSERVICEFILE e passa o nome do serviço por `--dbname`. Teste real revelou que libpq
não interpretava a URI recebida apenas por PGDATABASE no patch inicial; o mock foi
corrigido para exigir o argumento efetivamente consumido pelo cliente.

O primeiro dump foi gerado em 28/09 e copiado para diretório privado do Mac; hashes
SHA-256 iguais. Essa cópia externa é pontual, ainda não é rotina externa agendada.
O job diário da VM mantém a agenda existente às 03:15 UTC. O job foi executado com
ENV_FILE=/dev/null para não enviar mensagem de teste ao canal operacional.

Ensaio em container descartável `supabase/postgres:17.6.1.121`, network=none,
cron.launch_active_jobs=off, sem portas publicadas. Roles do catálogo preparadas sem
login; supabase_admin precisa ser superuser nesse ambiente isolado para restaurar
ownership de event triggers. pg_restore com ownership/ACLs, clean/if-exists e
exit-on-error terminou sem erro em três segundos na execução final. Esse tempo mede
apenas a restauração SQL com imagem já disponível, não o RTO completo do serviço.
Auth é restaurado como tabelas; isso não comprova funcionamento de login, envio de
email ou recuperação dos arquivos binários de Storage e dos segredos/configurações.

Verificação final: 46 tabelas com contagens iguais, 606 repasses e 23.497 itens;
conteúdo completo e somas por clínica/médico/competência iguais; nenhuma referência
órfã entre itens e repasses. Policies, flags RLS e constraints iguais. ACLs/ownership
normalizados de 47 relações e 33 funções iguais. Testes SQL de médico e gestor
retornaram somente o conjunto esperado; acesso anônimo negado.

Recriar o banco descartável a partir de template0 antes da restauração. Repetir
pg_restore --clean no mesmo banco pode preservar default privileges da tentativa
anterior e acrescentar grants a tabelas recriadas. Esse efeito foi detectado em duas
tabelas no ensaio, eliminado com banco vazio e conferido novamente. A comparação de
ACL deve ordenar entradas fora da collation do banco, pois a ordem textual pode
variar sem mudança de permissões. Execução final no banco vazio: dois segundos para
pg_restore. A imagem estava disponível; não representa RTO ponta a ponta.

## Copia externa automatica e criptografada (28/09/2026)

O job das 03:15 UTC agora chama `backup_offsite.py` antes de reter arquivos ou indicar
sucesso. `OFFSITE_REQUIRED=1` torna essa etapa obrigatoria. O bucket privado
`fluxboard-backups` fica no projeto Supabase do FluxBoard e nao tem policies para
anon/authenticated. O pacote e criptografado com GPG antes do envio; na VM fica
somente a chave publica. A chave privada de recuperacao fica no Mac, fora do diretorio
sincronizado de documentos, em `Library/Application Support/FluxBot/backup-keys/fluxboard`.
Ela precisa ser preservada em cofre de recuperacao; perder essa chave impede decifrar
as copias. Nenhum segredo deve ser colocado no Git ou no chat.

Conteudo do pacote: SQLite consistente, dump Postgres, roles sem senhas, codigo
implantado, requirements, arquivos de configuracao privados da VM, unit systemd,
cron e inventario/conteudo dos buckets Storage de aplicacao. O bucket de backups e
excluido da propria captura para evitar crescimento recursivo. Cada arquivo consta
em um manifesto com tamanho e SHA-256. Auth esta no dump como dados de banco;
configuracoes do painel Supabase, templates/SMTP/SSO, DNS e integracoes externas nao
sao exportadas automaticamente por essa rotina. O ensaio SQL nao substitui login/email.

Apos upload, o script baixa o objeto novamente e compara SHA-256. Somente entao
publica um marcador `daily/run-*.verified.json` e confere sua leitura. Retencao de
14 dias somente apos uma nova copia verificada; preserva pelo menos as duas ultimas
copias completas. Uploads incompletos nao provocam expurgo nem atualizam o estado local.
Arquivos sem marcador nao sao recuperacoes confirmadas e exigem manutencao se acumularem.
O pacote tem limite conservador de 48 MiB, abaixo do limite de 50 MiB do bucket;
crescimento acima disso gera falha explicita e exige ajustar capacidade/estrategia.
Na primeira execucao, o pacote ficou em cerca de 4,3 MB.

O bucket externo protege contra perda da VM; fica no mesmo projeto/conta do banco e
nao protege sozinho contra exclusao do projeto ou perda de acesso a essa conta. A
copia pontual no Mac permanece adicional. Nao foi contratado plano novo.

Monitor externo: `docs/sql/infra_backup_watchdog.sql` cria uma verificacao pg_cron a
cada 30 minutos no Supabase. Sem marcador novo por 30 horas, enfileira alerta ao
Telegram ja configurado no Vault; confirma HTTP 200 + ok=true antes de registrar
entrega. Repeticao no maximo a cada seis horas quando entregue; tentativas com falha
limitadas a 30 minutos. Nao registra token, chat, corpo da resposta ou dados de medicos.
Funcoes de controle e estado ficam sem acesso anon/authenticated/service_role.

Para restaurar, baixar o arquivo privado, decifrar com a chave de recuperacao e
conferir o manifesto antes de usar qualquer arquivo. Restaurar roles e dump somente
em banco vazio isolado, com rede/cron/webhooks desativados. Roles exportadas nao levam
senhas; recuperar credenciais separadamente a partir da configuracao protegida e dos
procedimentos do provedor. Nunca testar restore sobre producao.

### Ensaio da copia externa

Pacote final baixado diretamente do bucket no Mac, decifrado e verificado: 88 arquivos,
SQLite integro e configuracoes conferidas por manifesto, sem expor valores. Na VM foi
criado outro container isolado e restaurados roles + dump desse pacote externo.
Inicializar o Postgres descartavel com `initdb -U supabase_admin`: esse e o usuario
bootstrap (OID 10) do Supabase. No arquivo de trabalho para importar roles, omitir
somente `CREATE ROLE supabase_admin;`, pois initdb ja o criou. Preservar o original.
Isso conserva os grantors originais; iniciar com outro bootstrap causa erro em
`GRANTED BY supabase_admin`. Nao remover GRANTED BY nem relaxar permissoes da origem.

Roles e dump terminaram sem erro. Comparacao: 33 roles, 24 memberships, 9 policies,
39 foreign keys, permissoes de 48 relacoes/35 funcoes iguais; 606 repasses e 23.497
itens com conteudo/totais iguais. Acesso medico/gestor/anon validado novamente.
Ao comparar SQL de policies/constraints, fixar search_path=pg_catalog e normalizar a
ordenacao. O catalogo storage.objects diferiu apenas pelos dois objetos da propria
copia nova (arquivo e marcador), criados depois do dump. Nao havia arquivos de
aplicacao nos buckets; o caso com arquivo foi coberto por fixture sintetica.

Baseline 817 testes Python; final 835 aprovados. Quinze cenarios shell aprovados
no Linux; CI tambem aprovado. O primeiro CI shell identificou um erro no proprio
teste: arquivo de flock persistente era contado como diretorio temporario. A
checagem passou a procurar somente diretorios. Nao houve falha na suite Python.
