import type { Metadata } from "next";

import { LegalPage, Ph } from "../_legal/Legal";

export const metadata: Metadata = {
  title: "Política de Privacidade — PoolFlux",
  description: "Como o PoolFlux coleta, usa e protege dados pessoais, conforme a LGPD.",
};

export default function Privacidade() {
  return (
    <LegalPage title="Política de Privacidade">
      <p>
        Esta política explica como o PoolFlux trata dados pessoais, em conformidade com a Lei Geral de
        Proteção de Dados (Lei nº 13.709/2018 — LGPD).
      </p>

      <h2>1. Quem somos</h2>
      <p>
        O PoolFlux é operado por Rodrigo Moraes de Oliveira Informática (nome fantasia: RMOX Informática), CNPJ 21.729.698/0001-50, com sede na Rua Benedito da Cunha Campos, 535, Bloco 5B, apto. 202, Jardim Nazareth, Mogi Mirim/SP, CEP 13.806-610.
        Para qualquer assunto sobre privacidade, fale com nosso encarregado (DPO) pelo e-mail{" "}
        <a href="mailto:privacidade@poolfluxdata.com">privacidade@poolfluxdata.com</a>.
      </p>

      <h2>2. Nossos papéis</h2>
      <ul>
        <li>
          <strong>Dados do assinante</strong> (o técnico que contrata o serviço): somos o <em>controlador</em>.
        </li>
        <li>
          <strong>Dados dos clientes do técnico</strong> (nome, telefone, endereço, piscinas e visitas): o técnico
          é o <em>controlador</em> e nós atuamos como <em>operadores</em>, tratando esses dados apenas para prestar
          o serviço contratado e conforme as instruções do técnico.
        </li>
      </ul>

      <h2>3. Dados que tratamos</h2>
      <table>
        <thead><tr><th>Categoria</th><th>Exemplos</th></tr></thead>
        <tbody>
          <tr><td>Cadastro do assinante</td><td>nome, número de WhatsApp, código de verificação (guardado apenas em forma de hash e com validade curta)</td></tr>
          <tr><td>Pedido de teste gratuito</td><td>nome, número de WhatsApp, cidade e faixa de clientes (os dois últimos opcionais), origem do acesso, e o registro do seu consentimento para contato (versão do texto, data, IP e navegador)</td></tr>
          <tr><td>Assinatura e pagamentos</td><td>situação da assinatura e identificadores do Stripe. Dados de cartão e bancários ficam com o Stripe; não os armazenamos</td></tr>
          <tr><td>Conversas com o assistente</td><td>textos, áudios, fotos e documentos que você envia, e as respostas geradas</td></tr>
          <tr><td>Dados que você cadastra sobre seus clientes</td><td>nome, telefone, endereço, observações, dia de cobrança; piscinas (apelido, volume, tratamento, mensalidade); visitas (data, medições, observações, produtos aplicados, fotos); cobranças</td></tr>
          <tr><td>Registro de aceite</td><td>versão dos Termos e da Política aceita, data e hora, endereço IP e navegador, guardados como prova do seu consentimento</td></tr>
          <tr><td>Dados técnicos</td><td>registros de funcionamento e de erros necessários para operar e proteger o serviço</td></tr>
        </tbody>
      </table>

      <h2>4. Para que usamos e em que base legal</h2>
      <ul>
        <li><strong>Prestar o serviço contratado</strong> — registrar visitas, agendar, gerar cobranças e relatórios (execução de contrato, art. 7º, V).</li>
        <li><strong>Entrar em contato sobre o teste gratuito que você pediu</strong>, pelo WhatsApp (consentimento, art. 7º, I; você pode retirá-lo a qualquer momento pelo e-mail abaixo).</li>
        <li><strong>Verificar sua identidade</strong> pelo código enviado ao WhatsApp e <strong>prevenir fraudes e abusos</strong> (legítimo interesse, art. 7º, IX).</li>
        <li><strong>Cobrar a assinatura e cumprir obrigações fiscais e legais</strong> (execução de contrato e obrigação legal, art. 7º, II e V).</li>
        <li><strong>Melhorar a segurança e a estabilidade</strong> do serviço (legítimo interesse).</li>
        <li><strong>Prestar suporte e acompanhar o uso e o custo do serviço</strong>, inclusive com acesso da nossa equipe de administração aos dados da sua conta quando necessário (veja a seção 8) (execução de contrato e legítimo interesse).</li>
      </ul>
      <p>Não vendemos dados pessoais nem os usamos para publicidade de terceiros.</p>

      <h2>5. Com quem compartilhamos</h2>
      <p>Usamos fornecedores (suboperadores) para entregar o serviço:</p>
      <ul>
        <li><strong>OpenAI</strong> — o texto das mensagens é enviado para que o assistente as interprete e responda.</li>
        <li><strong>Groq</strong> — transcrição dos áudios que você envia.</li>
        <li><strong>Stripe</strong> — assinatura, cobranças e recebimento de pagamentos (Stripe Connect).</li>
        <li><strong>WhatsApp (Meta)</strong> — canal pelo qual você conversa com o assistente e pelo qual enviamos resumos e links.</li>
        <li><strong>Provedor de hospedagem e armazenamento</strong> — <Ph>NOME DO PROVEDOR E PAÍS</Ph>.</li>
      </ul>
      <p>
        Alguns desses fornecedores estão no exterior (por exemplo, nos Estados Unidos). Nesses casos, a
        transferência internacional ocorre com base no art. 33 da LGPD, com as salvaguardas contratuais
        oferecidas por esses fornecedores. Também podemos compartilhar dados para cumprir ordem legal ou
        regulatória.
      </p>

      <h2>6. Mensagens enviadas aos seus clientes</h2>
      <p>
        Quando você registra uma visita e o cliente tem telefone cadastrado, o assistente envia a ele, pelo
        WhatsApp, um resumo da visita (e as fotos anexadas), e, quando você confirma, links de pagamento. Como
        controlador desses dados, você é responsável por ter base legal para contatar seus clientes e por
        informá-los sobre esse tratamento.
      </p>

      <h2>7. Por quanto tempo guardamos</h2>
      <p>
        Mantemos seus dados enquanto sua conta estiver ativa. Depois do cancelamento, eles são excluídos ou
        anonimizados em até <Ph>PRAZO, EX.: 90 DIAS</Ph>, exceto o que precisarmos guardar para cumprir
        obrigação legal ou para o exercício regular de direitos. Você pode pedir a exclusão antes disso, nos
        termos da seção 9. O assistente usa apenas o trecho mais recente da conversa como contexto para
        responder.
      </p>

      <h2>8. Segurança</h2>
      <p>
        Adotamos medidas técnicas e organizacionais para proteger os dados, como isolamento entre as contas no
        banco de dados, armazenamento do código de verificação somente em forma de hash e acesso restrito à
        infraestrutura. O acesso da nossa equipe de administração aos dados de uma conta (cadastros, visitas,
        cobranças e conversas) é restrito a pessoas autorizadas, usado apenas para suporte, segurança e
        operação do serviço, e cada consulta é registrada em um histórico de auditoria. Também mantemos um
        histórico das alterações feitas pelo assistente nos seus cadastros (para permitir desfazer um erro),
        apagado automaticamente após 90 dias. Nenhum sistema é totalmente imune a incidentes; se ocorrer um incidente que possa
        causar risco relevante, comunicaremos os titulares e a ANPD conforme a LGPD.
      </p>

      <h2>9. Seus direitos</h2>
      <p>
        Nos termos do art. 18 da LGPD, você pode solicitar: confirmação de tratamento, acesso, correção,
        anonimização, bloqueio ou eliminação de dados desnecessários, portabilidade, informação sobre
        compartilhamento, revogação de consentimento (quando for a base legal) e oposição a tratamentos
        indevidos. Envie o pedido para <a href="mailto:privacidade@poolfluxdata.com">privacidade@poolfluxdata.com</a>. Se você é <em>cliente de um técnico</em>{" "}
        e quer exercer esses direitos, comece pelo próprio técnico, que é o controlador dos seus dados; nós o
        ajudaremos a atender o pedido.
      </p>

      <h2>10. Cookies</h2>
      <p>
        Este site não usa cookies de publicidade ou de análise de comportamento. A página de pagamento do
        Stripe pode usar cookies próprios, regidos pela política do Stripe.
      </p>

      <h2>11. Menores de idade</h2>
      <p>O serviço é destinado a profissionais maiores de 18 anos e não é direcionado a crianças.</p>

      <h2>12. Alterações</h2>
      <p>
        Podemos atualizar esta política. Mudanças relevantes serão comunicadas pelo WhatsApp ou por e-mail
        antes de entrarem em vigor.
      </p>

      <h2>13. Contato</h2>
      <p>
        Dúvidas sobre esta política: <a href="mailto:privacidade@poolfluxdata.com">privacidade@poolfluxdata.com</a>. Veja também os{" "}
        <a href="/termos">Termos de Uso</a>.
      </p>
    </LegalPage>
  );
}
