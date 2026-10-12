import type { Metadata } from "next";

import { LegalPage } from "../_legal/Legal";

export const metadata: Metadata = {
  title: "Termos de Uso — PoolFlux",
  description: "Condições para usar o assistente de WhatsApp PoolFlux.",
};

export default function Termos() {
  return (
    <LegalPage title="Termos de Uso">
      <p>
        Estes termos regulam o uso do PoolFlux, serviço de Rodrigo Moraes de Oliveira Informática (nome fantasia: RMOX Informática), CNPJ 21.729.698/0001-50{" "}
        (“PoolFlux”, “nós”). Ao assinar ou usar o serviço, você (“assinante”) declara que leu e concorda
        com eles e com a <a href="/privacidade">Política de Privacidade</a>.
      </p>

      <h2>1. O serviço</h2>
      <p>
        O PoolFlux é um assistente, acessado pelo WhatsApp, para técnicos de manutenção de piscinas. Ele
        permite cadastrar clientes e piscinas, registrar visitas (medições, produtos, fotos), agendar visitas,
        gerar cobranças por link de pagamento, consultar pendências e emitir relatórios e sugestões de dosagem.
      </p>

      <h2>2. Cadastro e conta</h2>
      <p>
        Para assinar, você informa seu nome e número de WhatsApp e confirma um código enviado a esse número.
        Você é responsável por manter o acesso ao número e por tudo que for feito a partir dele. O serviço é
        destinado a maiores de 18 anos e ao uso profissional.
      </p>

      <h2>3. Plano, pagamento e cancelamento</h2>
      <ul>
        <li>A assinatura custa <strong>R$ 99,90 por mês</strong>, cobrada de forma recorrente pelo Stripe.</li>
        <li>Não há fidelidade. Você pode cancelar a qualquer momento pelo link de gerenciamento da assinatura, que o assistente envia quando você pede.</li>
        <li>Na primeira contratação, você pode desistir em até <strong>7 dias corridos</strong> da cobrança e receber o valor de volta integralmente (art. 49 do Código de Defesa do Consumidor). Depois desse prazo, o cancelamento vale a partir do próximo ciclo, sem reembolso proporcional do período já pago. Peça o reembolso por <a href="mailto:admin@poolfluxdata.com">admin@poolfluxdata.com</a>.</li>
        <li>Podemos reajustar o preço, avisando com antecedência mínima de <strong>30 dias</strong>, pelo WhatsApp. Se não concordar, você pode cancelar antes do reajuste.</li>
      </ul>

      <h2>4. Cobranças a seus clientes</h2>
      <ul>
        <li>Os pagamentos dos seus clientes são processados pelo Stripe, por meio do Stripe Connect. Para receber, você precisa concluir o cadastro no Stripe e aceitar os termos dele.</li>
        <li>Sobre as cobranças geradas pelo PoolFlux incidem as taxas do Stripe e uma comissão da plataforma, hoje de <strong>7%</strong>. Podemos alterá-la com aviso prévio.</li>
        <li>O assistente pede sua confirmação antes de gerar uma cobrança ou enviar um link ao cliente. Confira o valor, o cliente e o vencimento antes de confirmar: você é responsável pelas cobranças que confirmar.</li>
        <li>A relação com seus clientes é sua. Cabe a você emitir documentos fiscais, recolher tributos e resolver disputas, contestações e estornos.</li>
      </ul>

      <h2>5. Uso de inteligência artificial</h2>
      <p>
        O assistente usa modelos de inteligência artificial, que podem errar ou interpretar mal uma mensagem.
        Revise os dados que ele registra e as ações que ele propõe. As sugestões de dosagem e análises de
        parâmetros são <strong>orientativas</strong> e não substituem sua avaliação técnica, o rótulo do
        fabricante dos produtos, nem as normas de segurança aplicáveis ao manuseio de produtos químicos.
      </p>

      <h2>6. Seus dados e os de seus clientes</h2>
      <p>
        Você é responsável pelos dados que cadastra e deve ter base legal para tratá-los e para contatar seus
        clientes pelo WhatsApp. Tratamos esses dados como operadores, para prestar o serviço, conforme a
        Política de Privacidade. Você continua dono do conteúdo que envia.
      </p>

      <h2>7. Uso aceitável</h2>
      <p>É proibido usar o serviço para:</p>
      <ul>
        <li>fins ilegais ou fraudulentos;</li>
        <li>enviar mensagens indesejadas (spam) ou conteúdo ofensivo a terceiros;</li>
        <li>cadastrar dados de pessoas sem ter base legal para isso;</li>
        <li>tentar acessar dados de outras contas, burlar limites ou fazer engenharia reversa do sistema.</li>
      </ul>

      <h2>8. Disponibilidade e terceiros</h2>
      <p>
        Trabalhamos para manter o serviço disponível, mas não garantimos funcionamento ininterrupto. O serviço
        depende de terceiros, como WhatsApp, Stripe e provedores de inteligência artificial e de hospedagem.
        Interrupções, mudanças de regras ou restrições impostas por eles — inclusive a limitação ou suspensão
        de um número de WhatsApp — podem afetar o serviço, e não nos responsabilizamos por esses eventos.
      </p>

      <h2>9. Propriedade intelectual</h2>
      <p>
        O software, a marca e o conteúdo do PoolFlux pertencem a nós ou a nossos licenciadores. Você recebe
        uma licença limitada, pessoal e não exclusiva para usar o serviço enquanto a assinatura estiver ativa.
      </p>

      <h2>10. Limitação de responsabilidade</h2>
      <p>
        Na máxima extensão permitida em lei, não respondemos por lucros cessantes, perda de oportunidades ou
        danos indiretos decorrentes do uso do serviço, nem por decisões tomadas com base em respostas do
        assistente sem a devida conferência. Nada nestes termos limita direitos que a lei não permita limitar.
      </p>

      <h2>11. Suspensão e encerramento</h2>
      <p>
        Podemos suspender ou encerrar a conta em caso de descumprimento destes termos, uso abusivo, risco à
        segurança ou inadimplência, com aviso quando possível. Você pode encerrar a sua a qualquer momento (seção 3).
      </p>

      <h2>12. Alterações nestes termos</h2>
      <p>
        Podemos atualizar estes termos. Avisaremos mudanças relevantes pelo WhatsApp ou por e-mail com
        antecedência razoável; continuar usando o serviço depois da data de vigência significa concordar com a
        nova versão.
      </p>

      <h2>13. Lei aplicável</h2>
      <p>
        Estes termos seguem as leis do Brasil.
      </p>

      <h2>14. Contato</h2>
      <p>Dúvidas sobre estes termos: <a href="mailto:admin@poolfluxdata.com">admin@poolfluxdata.com</a>.</p>
    </LegalPage>
  );
}
